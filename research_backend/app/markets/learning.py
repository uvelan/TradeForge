"""Local, evidence-linked practice feedback. No broker calls."""
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median

from fastapi import APIRouter
from .. import db
from . import history, intelligence as intel, providers, tape
from .contracts import IST, Venue, canonical, check, digest, units

router=APIRouter()

DRILLS={
    "MISSING_DATA":"Repeat on a contiguous session. Establish quote coverage before sizing.",
    "BUDGET":"Recalculate maximum quantity including both sides of costs.",
    "GAP":"Reprice the stop through a gap and compare loss to the initial budget.",
    "FRICTION":"Calculate gross and net expectancy separately and identify the cost of each fill.",
    "STOP":"Mark structural invalidation on the decision candle before revealing the exit.",
    "LOW_VOLUME":"Compare signal volume against the preceding 20 minutes before committing.",
    "LOSS":"Compare this decision with an earlier matching setup before changing the rules.",
}


def classify(result,bars):
    labels=[]
    if result["status"] in ("NO_ENTRY_QUOTE","UNPRICED"):
        labels.append("MISSING_DATA")
    if result["status"]=="RISK_BLOCKED":
        labels.append("BUDGET")
    i=result.get("decision")
    if i is not None and i>=20 and bars[i][5]*20<sum(b[5] for b in bars[i-20:i]):
        labels.append("LOW_VOLUME")
    if result["net"] is not None and result["net"]<0:
        if result["gross"]>=0:
            labels.append("FRICTION")
        if -result["net"]>result["planned_loss"]:
            labels.append("GAP")
        if result.get("reason","").startswith("STOP"):
            labels.append("STOP")
        if not labels:
            labels.append("LOSS")
    return labels


def signature(bars):
    if len(bars)<21 or bars[-1][0]-bars[-21][0]!=1200000:
        return None
    close=bars[-1][4]
    volume=sum(b[5] for b in bars[-21:-1])
    return (round((close/bars[-21][4]-1)*10000,2),
            round((max(b[2] for b in bars[-21:])-min(b[3] for b in bars[-21:]))*10000/close,2),
            round(bars[-1][5]*2000/volume,2) if volume else None)


def similar(data,day):
    now=signature(data["bars"])
    if not now:
        return []
    found=[]
    seen=set()
    for row in db.rows("""SELECT s.* FROM market_study s JOIN market_hours h ON s.source=h.id
        WHERE h.symbol=? AND h.venue=? AND h.basis=? AND h.provider=? AND h.day<?
        AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=s.source AND blocked=1)
        AND s.created<? ORDER BY s.created DESC LIMIT 300""",
        (day["symbol"],day["venue"],day["basis"],day["provider"],day["day"],
         datetime.fromtimestamp(data["cutoff"]/1000,UTC).isoformat(timespec="milliseconds").replace("+00:00","Z"))):
        previous=json.loads(row["payload"])
        check(digest(previous)==row["id"],"Changed study",409)
        result=previous["result"]
        if result["net"] is None or result["exit_ms"]+60000>data["cutoff"]:
            continue
        identity=(row["source"],result["decision"])
        if identity in seen:
            continue
        earlier=history.read(row["source"])
        before=signature(earlier["bars"][:result["decision"]+1])
        if not before or (now[2] is None)!=(before[2] is None):
            continue
        seen.add(identity)
        distance=sum(abs(a-b) for a,b in zip(now,before) if a is not None)
        found.append(dict(id=row["id"],source=row["source"],day=earlier["day"],distance=round(distance,2),
                          side=previous["request"]["side"],net=result["net"],scale=result["scale"]))
    return sorted(found,key=lambda x:x["distance"])[:5]


def reasoning(text):
    checks={"observation":r"high|low|range|trend|break|sweep|vwap|gap",
            "confirmation":r"volume|liquid|turnover|relative|participation",
            "invalidation":r"invalida|stop|fails?|cancel|reject",
            "risk":r"risk|size|quantity|loss|shares|units",
            "costs":r"slippage|fee|cost|spread|brokerage|charge",
            "alternative":r"skip|avoid|no trade|unless|wait|stand aside"}
    return {"method":"Topic coverage only. A mention does not establish correct reasoning.",
            "missing":[k for k,v in checks.items() if not re.search(v,text,re.I)]}


def verify_claim(claim,day,bar):
    check(isinstance(claim,dict),"No structured image reading")
    expected={"venue":day["venue"],"symbol":day["symbol"],"open_ms":bar[0]}
    mismatch=[k for k,v in expected.items() if claim.get(k)!=v]
    for name,value in zip(("open","high","low","close"),bar[1:5]):
        if units(claim.get(name),day["scale"])!=value:
            mismatch.append(name)
    if day["basis"]=="TRADE" and claim.get("volume")!=bar[5]:
        mismatch.append("volume")
    return {"status":"MISMATCH" if mismatch else "MATCHED_LABELS","differences":mismatch}


def verify_sequence(claim,day):
    check(isinstance(claim,dict),"Missing screenshot evidence")
    bars=day["bars"][-5:]
    candles=claim.get("candles")
    check(len(bars)==5 and isinstance(candles,list) and len(candles)==5,"Five labels required")
    check(bars[-1][0]-bars[0][0]==240000,"Discontinuous screenshot window")
    differences=[]
    for index,(label,bar) in enumerate(zip(candles,bars)):
        result=verify_claim(label,day,bar)
        differences.extend(str(index+1)+"."+field for field in result["differences"])
    if claim.get("timeframe")!="M1" or claim.get("cutoff_ms")!=day["cutoff"]:
        differences.append("timeframe or cutoff")
    if claim.get("indicators")!=day.get("indicators",{}):
        differences.append("indicator settings")
    if day.get("computed") is not None:
        import math
        readings=claim.get("readings",{})
        if not isinstance(readings,dict) or set(readings)!=set(day["indicators"]):
            differences.append("visible indicator names")
        else:
            for name,value in readings.items():
                expected=day["computed"].get(name)
                tolerance=.050001 if name=="RSI" else .500001/day["scale"]
                if (type(value) not in (int,float) or expected is None or not math.isfinite(value)
                        or abs(value-expected)>tolerance):
                    differences.append(name+" reading")
    return dict(status="MISMATCH" if differences else "MATCHED_SEQUENCE",differences=differences)


@router.post("/practice/{key}")
def grade(key:str,answer:str):
    check(answer in DRILLS,"Choose a practice topic")
    row=db.one("SELECT payload,source FROM market_study WHERE id=?",(key,))
    check(row,"Unknown scenario",404)
    data=json.loads(row["payload"])
    check(digest(data)==key,"Changed paper evidence",409)
    topics=classify(data["result"],history.read(row["source"])["bars"])
    check(topics,"No flagged scenario",409)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("SELECT 1 FROM cash_revision WHERE id=? AND blocked=1",(row["source"],)).fetchone(),
              "Quarantined scenario",409)
        conn.execute("INSERT OR IGNORE INTO study_attempt VALUES(?,?,?,?,?)",
                     (key,topics[0],answer,int(answer in topics),providers.now()))
        result=conn.execute("SELECT * FROM study_attempt WHERE study=?",(key,)).fetchone()
    return dict(result,exercise=DRILLS[result["topic"]])


def progress(venue,day):
    try:
        end=date.fromisoformat(day)
    except ValueError:
        check(False,"Invalid review day")
    start=end-timedelta(days=6)
    records=db.rows("""SELECT s.id,s.source,s.payload,s.journal,h.day,h.symbol,a.answer,a.correct FROM market_study s
        LEFT JOIN study_attempt a ON a.study=s.id
        JOIN market_hours h ON h.id=s.source WHERE h.venue=? AND h.day BETWEEN ? AND ?
        AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=s.source AND blocked=1)
        ORDER BY h.day DESC,s.rowid DESC LIMIT 1001""",(venue,start.isoformat(),end.isoformat()))
    check(len(records)<=1000,"Too many studies for one weekly report",409)
    periods={}
    for name,since in (("daily",end),("weekly",start)):
        counts=Counter()
        competency=defaultdict(lambda:dict(attempts=0,correct=0))
        by_currency=defaultdict(list)
        cases=[]
        for row in records:
            if row["day"]<since.isoformat():
                continue
            data=json.loads(row["payload"])
            check(digest(data)==row["id"],"Changed paper evidence",409)
            r=data["result"]
            labels=classify(r,history.read(row["source"])["bars"])
            counts.update(labels)
            if labels and row["answer"]:
                score=competency[labels[0]]
                score["attempts"]+=1
                score["correct"]+=row["correct"]
            if r["net"] is not None:
                by_currency[r["currency"]].append(r["net"]/r["scale"])
            if labels and len(cases)<20:
                cases.append(dict(answer=row["answer"],correct=row["correct"],id=row["id"],journal=row["journal"],symbol=row["symbol"],day=row["day"],
                                  flags=labels,lesson=DRILLS[labels[0]],status=r["status"],
                                  net=r["net"],scale=r["scale"],currency=r["currency"],
                                  side=data["request"]["side"],reason=r.get("reason"),
                                  note=data["request"]["note"][:240]))
        periods[name]=dict(start=since.isoformat(),end=end.isoformat(),flags=dict(counts),cases=cases,competency=dict(competency),
            practice=[dict(topic=k,count=n,exercise=DRILLS[k]) for k,n in counts.most_common(3)],
            outcomes={k:dict(samples=len(v),losses=sum(x<0 for x in v),mean_net=round(sum(v)/len(v),5))
                      for k,v in by_currency.items()})
    return dict(venue=venue,topics=sorted(DRILLS),periods=periods,scope="Overlapping paper studies, not portfolio returns")


@router.get("/progress")
def report(venue:Venue,day:str):
    return progress(venue,day)


@router.get("/premarket")
def premarket(venue:Venue):
    check(venue!="FX","Choose Indian cash")
    from .calendar import previous_session, schedule
    today=datetime.fromtimestamp(providers.now()/1000,IST).date().isoformat()
    expected=previous_session(venue,date.fromisoformat(today))
    current=schedule(venue,date.fromisoformat(today))
    stamp=providers.now()
    history_rows=db.rows("""WITH ranked AS (
       SELECT id,symbol,day,row_number() OVER(PARTITION BY symbol,day ORDER BY rowid DESC) rev
       FROM market_hours WHERE venue=? AND day<? AND basis='TRADE'
       AND NOT EXISTS (SELECT 1 FROM cash_revision r WHERE r.id=market_hours.id AND blocked=1) AND missing=0
       AND json_extract(payload,'$.through')=json_extract(payload,'$.end')),
       recent AS (SELECT *,row_number() OVER(PARTITION BY symbol ORDER BY day DESC) n FROM ranked WHERE rev=1)
       SELECT * FROM recent WHERE n<=6 ORDER BY symbol,n""",(venue,today))
    quotes=defaultdict(list)
    for item in history_rows:
        session=history.read(item["id"])
        bars=session["bars"]
        quotes[item["symbol"]].append((session["day"],bars[-1][4],sum(b[5] for b in bars),session["id"]))
    latest=max((series[0][0] for series in quotes.values()),default=None)
    # Require the effective preceding session, not the next available stored
    # row. A gap truncates the baseline and cannot seed an opening candidate.
    required=[]
    day=expected
    for _ in range(6):
        if day is None:
            break
        required.append(day.isoformat())
        day=previous_session(venue,day)
    rows=[]
    for symbol,series in quotes.items():
        last=series[0]
        consecutive=[]
        for label,session in zip(required,series):
            if label!=session[0]:
                break
            consecutive.append(session)
        prior=consecutive[1:]
        volume=median([r[2] for r in prior]) if prior else 0
        rows.append(dict(symbol=symbol,session_id=last[3],last_session=last[0],baseline=len(prior),
            change=intel.ratio(last[1]-prior[0][1],prior[0][1],100) if prior else None,
            volume_ratio=intel.ratio(last[2],volume),
            five_session_change=intel.ratio(last[1]-prior[-1][1],prior[-1][1],100) if len(prior)==5 else None))
    intel.enrich(rows,venue,stamp)
    sectors=defaultdict(list)
    five=defaultdict(list)
    for row in rows:
        if row["change"] is None:
            row.update(status="NO TRADE",reason="Missing adjacent verified sessions. Last saved "+row["last_session"])
            continue
        if row["five_session_change"] is not None:
            five[row["sector"]].append(row["five_session_change"])
        sectors[row["sector"]].append(row["change"])
        row["status"]="WATCH" if current and not current.closed and row["volume_ratio"] and row["volume_ratio"]>=1.5 and row["news"] and (
            expected and expected.isoformat()==latest) else "NO TRADE"
        row["reason"]=("Prior relative volume and news. Await closed bars and executable spread."
                       if row["status"]=="WATCH" else "Missing verified session, prior volume expansion or timely news.")
    if current and not current.closed:
        after_open(rows,venue,date.fromisoformat(today),stamp)
    rows.sort(key=lambda r:(r["status"]=="NO TRADE",-(r["volume_ratio"] or 0),-abs(r["change"] or 0),r["symbol"]))
    benchmark="NIFTY50" if venue=="NSE" else "SENSEX"
    index=db.one("""SELECT id FROM market_hours WHERE symbol=? AND venue=? AND day=?
              AND basis='INDEX' AND missing=0 AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
              ORDER BY rowid DESC LIMIT 1""",(benchmark,venue,latest))
    index_move=None
    volatility=None
    if index:
        bars=history.read(index["id"])["bars"]
        index_move=intel.ratio(bars[-1][4]-bars[0][1],bars[0][1],100)
        volatility=intel.ratio(max(b[2] for b in bars)-min(b[3] for b in bars),bars[0][1],100)
    changes=[r["change"] for r in rows if r["change"] is not None]
    market=median(changes) if changes else None
    context=[dict(title=x["title"],source=x["source"],published=x["published"],values=x["values"])
             for x in intel.facts(venue,stamp,kind="MACRO",symbol="*",limit=12) if stamp-x["known"]<=7*86400000]
    context.extend(dict(title=x["title"],source=x["source"],published=x["published"],values=x["values"])
                   for x in intel.facts(venue,stamp,kind="NEWS",symbol="*",limit=12)
                   if not x.get("archival") and stamp-x["known"]<=7*86400000)
    return dict(asof=stamp,session=latest,rows=rows,benchmark=benchmark,index_intraday_pct=index_move,
        index_range_pct=volatility,macro=context,universe="Saved complete cash sessions",
        sectors={k:dict(n=len(v),relative_pp=round(sum(v)/len(v)-market,3),
                        five_day_mean=round(sum(five[k])/len(five[k]),3) if five[k] else None,
                        five_day_sample=len(five[k]),mean_change=round(sum(v)/len(v),3),advances=sum(x>0 for x in v)) for k,v in sectors.items()},
        regime=dict(advances=sum(v>0 for v in changes),declines=sum(v<0 for v in changes),
                    excluded=len(rows)-len(changes),median_move=market),
        warning="Prior volume and recent headlines only. Require current structure and volume confirmation.")


def after_open(rows,venue,day,at):
    """Read committed observations only. No network calls or broker actions."""
    from .calendar import segments
    from . import portfolio
    windows=segments(venue,day)
    if at<windows[0][0]:
        return
    opening,close=windows[0]
    capture=db.one("""SELECT * FROM market_capture WHERE venue=? AND state='RUNNING'
        AND heartbeat BETWEEN ? AND ? AND deadline>?""",(venue,at-45000,at,at))
    cutoff=at//60000*60000
    for item in rows:
        if item["status"]!="WATCH":
            continue
        item.update(status="NO TRADE",reason="Require six complete minutes and a fresh two-sided recording.")
        start=opening
        if (cutoff<start+6*60000 or at>=min(close,opening+30*60000)
                or not capture or capture["started"]>start):
            continue
        observations=db.rows("""SELECT * FROM market_quote WHERE session=? AND symbol=?
            AND received>=? AND received<=? ORDER BY seq DESC LIMIT 4097""",
            (capture["id"],item["symbol"],start,at))
        if not observations or len(observations)>4096:
            continue
        quote=observations[0]
        if (quote["quality"]!="OBSERVED" or not 0<=at-quote["observed"]<=10000 or
                not 0<(quote["bid"] or 0)<=(quote["ask"] or 0)):
            continue
        bars={}
        previous=prior=None
        for q in reversed(observations):
            ms=q["observed"]//60000*60000
            if (q["quality"]!="OBSERVED" or not start<=q["observed"]<=q["received"]<=min(at,ms+60000)
                    or q["received"]-q["observed"]>10000 or not q["last"]
                    or not 0<(q["bid"] or 0)<=(q["ask"] or 0)
                    or q["volume"] is None or (previous is not None and q["volume"]<previous)
                    or (prior and (q["observed"]<=prior["observed"] or q["received"]<prior["received"]))):
                bars.clear()
                break
            previous=q["volume"]
            prior=q
            if start<=ms<cutoff:
                bar=bars.setdefault(ms,[q["last"],q["last"],0,0])
                bar[0]=max(bar[0],q["last"])
                bar[1]=min(bar[1],q["last"])
                bar[2]=q["last"]
                bar[3]=q["volume"]
        if sorted(bars)!=list(range(start,cutoff,60000)):
            continue
        series=[bars[t] for t in sorted(bars)]
        baseline=series[4][3]-series[0][3]
        relative=intel.ratio(series[-1][3]-series[-2][3],baseline,4)
        high=max(v[0] for v in series[:5])
        low=min(v[1] for v in series[:5])
        last=series[-1][2]
        side="LONG" if last>high else "SHORT" if last<low else None
        spread=quote["ask"]-quote["bid"]
        cost=spread+sum(portfolio.fees(venue,True,quote["ask"]).values())+sum(
            portfolio.fees(venue,False,quote["bid"]).values())
        item.update(opening_range=[opening,opening+300000],closed_at=cutoff,live_relative=relative,spread_paise=spread,estimated_unit_cost=cost,
                    observed=quote["observed"],recording=capture["id"],sequence=quote["seq"])
        if side and relative and relative>=1.5 and cost<abs(last-(high if side=="LONG" else low)):
            item.update(status=side,invalidation=high if side=="LONG" else low,
                        reason="Closed five-minute range break with volume expansion. One-share cost estimate.")
        else:
            item.update(reason="No confirmed break, insufficient volume or costs exceed breakout distance.")


def ledger_flags(book):
    """Descriptive prompts, never diagnoses. Keep exact entry times for inspection."""
    flags=[]
    entries=[f for f in book["fills"] if f["reason"]=="ENTRY"]
    for i,entry in enumerate(entries):
        prior=[t for t in book["closed"] if t["at"]<entry["at"]]
        if prior and prior[-1]["net"]<0 and entry["at"]-prior[-1]["at"]<=300000:
            flags.append(dict(symbol=entry["symbol"],at=entry["at"],flag="RAPID_REENTRY",
                              prior=prior[-1]["at"],exercise="Check for a fresh setup after the preceding loss."))
        if i>=3 and entry["at"]-entries[i-3]["at"]<=600000:
            flags.append(dict(symbol=entry["symbol"],at=entry["at"],flag="CLUSTERED_ENTRIES",
                              exercise="Reconstruct combined risk across four entries inside ten minutes."))
    for trade in book["closed"]:
        if trade["net"] < -trade["risk"]:
            flags.append(dict(symbol=trade["symbol"],at=trade["at"],flag="RISK_OVERRUN",
                              exercise="Compare the realized loss, gap and fees against the initial risk."))
        if trade["reason"]=="MANUAL_EXIT" and 0<=trade["at"]-trade["opened"]<60000:
            flags.append(dict(symbol=trade["symbol"],at=trade["at"],flag="EARLY_EXIT",
                              held_ms=trade["at"]-trade["opened"],
                              exercise="Manual exit within one minute. Compare the exit with the original invalidation."))
        if trade["reason"]=="HALT":
            flags.append(dict(symbol=trade["symbol"],at=trade["at"],flag="HALT_EXIT",
                              exercise="Record why the halt preceded the planned exit."))
    return flags


def paper_evidence(row, state):
    from . import portfolio
    key, book = row["id"], state["book"]
    session = state.get("exit_session", row["session"])
    ledger=digest(book)
    evidence=dict(account=key,session=session,cursor=row["cursor"],venue=state["venue"],
                  rules=digest(json.loads(row["config"])),ledger=ledger,trades=book["closed"],
                  metrics=portfolio.metrics(book),flags=ledger_flags(book))
    return evidence


def paper_note(evidence):
    session, ledger = evidence["session"], evidence["ledger"]
    return (f"Recording {session} through sequence {evidence['cursor']}. Ledger {ledger}. "
                  f"Closed trades {len(evidence['trades'])}. Net paise {evidence['metrics']['net']}. "
                  "Separate paper scenario. Do not pool with overlapping accounts.")


@router.post("/forward/{key}/journal")
def journal_forward(key:str):
    from . import forward, safety
    from .. import domain
    from ..schemas import JournalInput
    row=db.one("SELECT * FROM desk_forward WHERE id=?",(key,))
    check(row and row["status"] in ("HALTED","COMPLETE","RECONCILED"),"Finish paper exits before review",409)
    try:
        state=safety.exposure(row)
    except (ValueError,KeyError,TypeError,AttributeError):
        check(False,"Invalid paper ledger",409)
    book=state["book"]
    check(not book["positions"] and book["closed"],"Require a closed paper trade",409)
    session=state.get("exit_session",row["session"])
    proof=forward.replay(key,session,row["cursor"],final=True)
    check(proof["book"]["fills"]==book["fills"] and proof["book"]["closed"]==book["closed"]
          and proof["book"]["cash"]==book["cash"],"Replayed outcome differs",409)
    evidence=paper_evidence(row,state)
    ledger=evidence["ledger"]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current=conn.execute("SELECT * FROM desk_forward WHERE id=?",(key,)).fetchone()
        check(current and dict(current)==row,"Paper account changed during review",409)
        existing=conn.execute("SELECT * FROM paper_journal WHERE account=?",(key,)).fetchone()
        if existing:
            check(existing["ledger"]==ledger,"Linked ledger mismatch",409)
            journal=existing["journal"]
            evidence=json.loads(existing["evidence"])
        else:
            text=paper_note(evidence)
            journal=domain.insert_journal(conn,JournalInput(kind="R",title=f"{state['venue']} forward paper {key}",
                                          content=text,tags=["paper","forward",state["venue"].lower()]))[0]
            conn.execute("INSERT INTO paper_journal VALUES(?,?,?,?)",(key,ledger,journal,canonical(evidence)))
    domain.journal_materialize()
    return dict(evidence,journal=journal)
