"""Paper-only forward accounts. Consume committed sequences, never call a broker."""

import asyncio
import json
from contextlib import nullcontext
import logging
from datetime import datetime
from uuid import uuid4
from typing import Literal

from pydantic import Field

from ..worker_lifecycle import owned_thread
from .. import db
from . import calendar, portfolio as pf, providers, store, tape
from .contracts import IST, Input, canonical, check, digest


class Start(Input):
    rule_id: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")
    session: str = Field(pattern=r"^[a-f0-9]{32}$")
    rules: pf.Rules


def create(req):
    check(not req.rules.screen_id,"Saved research screens apply to historical tests only")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone(),
              "Paper trading locked after emergency halt",409)
        at = providers.now()
        store.expire(conn, at)
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (req.session,)).fetchone()
        check(session and session["state"]=="RUNNING" and session["venue"] in ("NSE","BSE")
              and session["heartbeat"]<=at<session["deadline"],
              "Attach to an active Indian recording",409)
        start, end = calendar.bounds(session["venue"], datetime.fromtimestamp(at/1000, IST).date())
        end_ms = int(end.timestamp()*1000)
        check(at < end_ms - (req.rules.window+3)*60000,"Insufficient market time")
        check(all(f.comparison in json.loads(session["symbols"]) for f in req.rules.gates()
                  if f.pattern in ("SMT","PSP")),"SMT requires a peer in this same recording",409)
        check(req.rules.sector_limit_bps==10000 or set(json.loads(session["symbols"]))<=req.rules.sectors.keys(),
              "Provide sectors for the whole recording",409)
        pf.tariff(req.rules,session["venue"],at)
        settings = canonical(req.rules.model_dump())
        selected=pf.saved_version(session["venue"],req.rules,req.rule_id)
        for old in conn.execute("SELECT id,config,state FROM desk_forward WHERE session=?",(req.session,)):
            if pf.Rules.model_validate_json(old["config"])==req.rules:
                check(not req.rule_id or json.loads(old["state"]).get("matching_version")==req.rule_id,
                      "This recording already has the same settings under another version.",409)
                return {"id":old["id"]}
        check(conn.execute("SELECT count(*) FROM desk_forward WHERE status IN ('RUNNING','EXITING')").fetchone()[0]<6,
              "Six active forward accounts maximum",409)
        key = uuid4().hex
        state = dict(venue=session["venue"], book=pf.new(req.rules), lanes={}, ignored=0,
                     segments=calendar.segments(session["venue"],start.date()),
                     matching_version=selected,
                     opening=int(start.timestamp()*1000), version=5, start=max((at//60000+1)*60000,int(start.timestamp()*1000)), end=end_ms)
        if len(state["segments"]) > 1:
            # The presence of this field freezes the new semantics into the first
            # checkpoint. Old batches must replay byte-for-byte as recorded.
            state["observed_minutes"] = {}
        conn.execute("INSERT INTO desk_forward VALUES(?,?,?,?,?,?,?,?)",
                     (key,req.session,settings,canonical(state),session["observations"],at,"RUNNING",at))
    return {"id": key}


class Instruction(Input):
    symbol: str = Field(pattern="^[A-Z0-9][A-Z0-9&.-]{0,19}$")
    session: str = Field(pattern="^[a-f0-9]{32}$")
    cursor: int = Field(ge=0,le=2**53-1)
    action: Literal["BUY","SELL","CANCEL","EXIT","TIGHTEN"]
    stop_paise: int | None = Field(default=None,ge=1,le=10**12)


def instruct(key,req):
    """Stage a paper decision against a specific committed recording cursor."""
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run=conn.execute("SELECT * FROM desk_forward WHERE id=?",(key,)).fetchone()
        check(run and run["status"]=="RUNNING" and run["session"]==req.session
              and run["cursor"]==req.cursor,"Account changed. Refresh the chart.",409)
        check(not conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone(),
              "Paper entries locked",409)
        session=conn.execute("SELECT * FROM market_capture WHERE id=?",(req.session,)).fetchone()
        at=providers.now()
        check(session and session["state"]=="RUNNING" and req.symbol in json.loads(session["symbols"])
              and 0<=at-session["heartbeat"]<=45000 and at<session["deadline"],
              "Active recording required",409)
        state=json.loads(run["state"])
        book=state["book"]
        rules=pf.Rules.model_validate_json(run["config"])
        check(rules.manual_paper and not book["halted"],"Choose a manual paper account",409)
        lane=state["lanes"].setdefault(req.symbol,{"bars":[]})
        pos=book["positions"].get(req.symbol)
        if req.action=="CANCEL":
            check(lane.pop("pending",None),"No pending entry",409)
        elif req.action=="EXIT":
            check(pos and not pos.get("manual_exit"),"No position or exit already pending",409)
            pos["manual_exit"]=at
        else:
            check(req.cursor==session["observations"],"Wait for the paper worker to catch up",409)
            q=conn.execute("""SELECT * FROM market_quote WHERE session=? AND symbol=?
                     ORDER BY seq DESC LIMIT 1""",(req.session,req.symbol)).fetchone()
            check(q and eligibility(state,{},q,at,session)=="ELIGIBLE" and at>=state["start"],
                  "No fresh two-sided observation",409)
            if req.action=="TIGHTEN":
                check(pos and req.stop_paise and not pos.get("manual_exit") and not pos.get("tighten"),
                      "Choose a position without a pending change",409)
                side=pos["side"]
                price=q["bid"] if side==1 else q["ask"]
                check(side*pos["stop"]<side*req.stop_paise<side*price,
                      "Only tighten protection on the correct side of the quote",409)
                pos["tighten"]=[at,req.stop_paise]
            else:
                check(at<state["end"]-60000 and not pos and not lane.get("pending")
                      and req.symbol not in book["used"],"No new risk available for this symbol",409)
                lane["pending"]=dict(side=1 if req.action=="BUY" else -1,after=at,
                    until=min(at+60000,session["deadline"],state["end"]-60000))
        conn.execute("UPDATE desk_forward SET state=?,updated=? WHERE id=?",(canonical(state),at,key))
        conn.execute("INSERT INTO paper_audit(created,account,action,evidence) VALUES(?,?,?,?)",
                     (at,key,req.action,canonical(req.model_dump())))
        return dict(account=key,action=req.action,at=at,routing=False)


def eligibility(state, lane, q, at, session):
    observed, received = q["observed"], q["received"]
    if type(observed) is not int or type(received) is not int:
        return "CLOCK"
    if (session["state"] != "RUNNING" or not 0 <= at-session["heartbeat"] <= 45000
            or at >= min(session["deadline"], state["end"]) or observed < session["started"]):
        return "INACTIVE"
    if state.get("segments") and not any(a<=observed<=at<b for a,b in state["segments"]):
        return "BREAK"
    if q["quality"] != "OBSERVED" or not q["last"] or not 0 < (q["bid"] or 0) <= (q["ask"] or 0):
        return "NO_BOOK"
    if not observed <= received <= at or at-observed > 10000:
        return "CLOCK"
    if received > (observed//60000+1)*60000:
        return "LATE_MINUTE"
    if observed <= lane.get("last_observed", -1) or received < lane.get("last_received", -1):
        return "REORDERED"
    return "ELIGIBLE"


def peer_ready(state,lane,at):
    # Older committed checkpoints replay with their original clock policy.
    if state.get("version",0)<5 and not state.get("peer_clock"):
        return True
    observed,received=lane.get("last_observed"),lane.get("last_received")
    return (type(observed) is int and type(received) is int and observed<=received<=at
            and at-observed<=10000 and not lane.get("incomplete"))


def apply(state, r, q, at, session):
    """All clocks are epoch milliseconds. Replay supplies the recorded evaluation instant."""

    name = q["symbol"]
    book, venue = state["book"], state["venue"]
    lane = state["lanes"].setdefault(name, {"bars":[]})
    if (state.get("version",0)>=5 or state.get("peer_clock")) and "transport" in q.keys():
        transport=q["transport"]
        if state.get("transport",transport)!=transport:
            # Reconnect or stream/snapshot switch invalidates both sides of a setup.
            # The position ledger and its outstanding exits survive the reset.
            state["interrupted"]=True
            for other in state["lanes"].values():
                for field in ("bar","pending","evaluated","volume","mark"):
                    other.pop(field,None)
                other.update(bars=[],incomplete=True,result="INSUFFICIENT_DATA",trace=dict(reason="TRANSPORT_CHANGE"))
        state["transport"]=transport
    ms = q["observed"]
    reason = eligibility(state, lane, q, at, session)
    pending = lane.get("pending")
    if pending and at >= pending["until"]:
        lane.pop("pending")
        if reason == "ELIGIBLE":
            reason = "EXPIRED"
    if reason not in ("ELIGIBLE", "EXPIRED"):
        state["ignored"] += 1
        lane.update(gap=True, volume=None)
        lane.pop("pending",None)
        return reason
    segment=next((a for a,b in state.get("segments",[]) if a<=ms<b),None)
    if segment and lane.get("segment",segment)!=segment:
        history = []
        if "observed_minutes" in state:
            # An exchange recess resets pending orders and depth. Retain closed
            # evidence for the opening range, without filling any missing bars.
            history = lane["bars"]
            if lane.get("bar") and not lane.get("incomplete") and not lane.get("gap"):
                history.append(lane["bar"])
        lane.clear()
        lane["bars"] = history
    if "observed_minutes" in state and ms >= state["start"]:
        counts = state["observed_minutes"]
        if ms // 60000 != lane.get("last_observed", -1) // 60000:
            counts[name] = counts.get(name, 0) + 1
    lane.update(last_observed=ms,last_received=q["received"],segment=segment)
    if state.get("version",0)>=4:
        lane["mark"]=[ms,q["bid"],q["ask"]]
    if ms < state["start"]:
        lane["volume"] = q["volume"]
        return "WARMUP"
    if at >= state["end"]-60000:
        book["halted"] = True
    if lane.get("bar") and ms//60000 > lane["bar"][0]//60000+1:
        lane["gap"] = True
        lane.pop("pending",None)
    # A repeated snapshot is not evidence of replenishment. Only increases
    # at an unchanged price, or a new price, add displayed capacity.
    before_fills=len(book["fills"])
    if r.depth:
        for price,size in (("bid","buy_qty"),("ask","sell_qty")):
            prior=lane.get(price,{})
            displayed=max(0,(q[size] or 0)-r.queue_ahead)
            consumed=min(displayed,prior.get("consumed",0)) if prior.get("price")==q[price] else 0
            lane[price]=dict(price=q[price],displayed=displayed,consumed=consumed)

    def depth(side):
        if not r.depth:
            return None
        level=lane["ask" if side==1 else "bid"]
        return level["displayed"]-level["consumed"]

    if name in book["positions"]:
        pos = book["positions"][name]
        px = q["bid"] if pos["side"]==1 else q["ask"]
        if ms > pos["opened"] and ms > state.get("halt_after",0):
            if pos.get("tighten") and ms>pos["tighten"][0]:
                _,stop=pos.pop("tighten")
                pos["stop"]=pos["side"]*max(pos["side"]*pos["stop"],pos["side"]*stop)
            if pos.get("manual_exit") and ms>pos["manual_exit"]:
                pos["waiting"]=["MANUAL_EXIT",pos["quantity"]]
            pf.manage(book,r,venue,name,[ms,px,px,px,px,0],force=book["halted"],capacity=depth(-pos["side"]))
    pending = lane.get("pending")
    if pending and any(not peer_ready(state,state["lanes"].get(peer,{}),at)
                       or state["lanes"].get(peer,{}).get("gap") or
                       not state["lanes"].get(peer,{}).get("bars") or
                       state["lanes"][peer]["bars"][-1][0]!=lane.get("evaluated")
                       for peer in pending.get("peers",[])):
        lane.pop("pending")
        if state.get("version",0)>=5 or state.get("peer_clock"):
            lane.update(result="INSUFFICIENT_DATA",trace=dict(reason="PEER_UNAVAILABLE",at=at))
        pending=None
    if pending and ms >= pending["after"]+r.latency_ms and ms > pending["after"] and q["received"] > pending["after"]:
        if at < pending["until"] and not book["halted"]:
            direction = pending["side"]
            pf.enter(book,r,venue,name,direction,q["ask"] if direction==1 else q["bid"],ms,capacity=depth(direction))
        lane.pop("pending")
    if r.depth:
        for fill in book["fills"][before_fills:]:
            lane["ask" if fill["side"]==1 else "bid"]["consumed"]+=fill["quantity"]
    before = lane.get("bar")
    closed = tape.aggregate(lane,q,venue)
    if lane.pop("gap",False) or (before and ms//60000 > before[0]//60000+1):
        if state.get("version",0)>=4:
            state["interrupted"]=True
        lane["bars"] = []
        lane.pop("pending",None)
        lane["incomplete"] = True
        return "GAP"
    if closed and not book["halted"] and name not in book["used"]:
        if lane.pop("incomplete",False):
            return "PARTIAL"
        lane["bars"].append(closed)
        if not r.manual_paper:
            evaluate(state,r,at)

    return reason


def evaluate(state,r,at):
    # Either side may finish first. Never read beyond the common completed bar.
    comparisons={g.comparison for g in r.gates() if g.pattern in ("SMT","PSP")}
    lanes=state["lanes"]
    for name,lane in lanes.items():
        bars=lane["bars"]
        if not bars or name in state["book"]["used"] or lane.get("gap"):
            continue
        last=bars[-1][0]
        if last<=lane.get("evaluated",-1):
            continue
        if at>=last+120000 or not peer_ready(state,lane,at) or any(peer==name or not lanes.get(peer,{}).get("bars")
                or not peer_ready(state,lanes[peer],at) or lanes[peer].get("gap") or lanes[peer]["bars"][-1][0]!=last for peer in comparisons):
            if state.get("version",0)>=4:
                lane["trace"]=dict(reason="STALE_OR_PEER_MISALIGNED",cutoff=last+60000)
            lane["result"]="INSUFFICIENT_DATA"
            continue
        peers={peer:lanes[peer]["bars"] for peer in comparisons}
        trace=dict(cutoff=last+60000) if state.get("version",0)>=4 else None
        direction=pf.signal(r,bars,None,peers,name,state.get("opening",state["end"]-375*60000),lane.get("segment"),
                            trace=trace,legacy=trace is None)
        lane.update(evaluated=last,result="SIGNAL" if direction else "NO_SIGNAL")
        if trace is not None:
            lane["trace"]=trace
            if trace["reason"] in ("WARMUP","GAP","GATE_DATA_MISSING","OPENING_MISSING"):
                lane["result"]="INSUFFICIENT_DATA"
        if direction:
            lane["pending"]=dict(side=direction,after=at,until=last+120000,peers=sorted(comparisons))


def step(key, clock=None):
    # Lock before loading risk, lease and cursor. A halt or another worker cannot
    # interleave a stale decision with its ledger entry.
    clock = clock or providers.now
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = conn.execute("SELECT * FROM desk_forward WHERE id=?", (key,)).fetchone()
        if not run or run["status"] not in ("RUNNING","EXITING"):
            return
        state = json.loads(run["state"])
        session_id = state.get("exit_session", run["session"])
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (session_id,)).fetchone()
        rows = conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty,
            (SELECT max(first_seq) FROM desk_transport t WHERE t.session=q.session AND t.first_seq<=q.seq) transport
            FROM market_quote q
            LEFT JOIN desk_book b ON b.session=q.session AND b.seq=q.seq
            WHERE q.session=? AND q.seq>? ORDER BY q.seq LIMIT 256""",
                            (session_id,run["cursor"])).fetchall()
        r = pf.Rules.model_validate_json(run["config"])
        cursor = run["cursor"]
        book = state["book"]
        if conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone():
            book["halted"] = True
        if rows:
            if state.get("version",0)<5 and any(g.pattern in ("SMT","PSP") for g in r.gates()):
                if not state.get("peer_clock"):
                    for lane in state["lanes"].values():
                        lane.pop("pending",None)
                        lane.update(bars=[],incomplete=True)
                        lane.pop("bar",None)
                    state.update(peer_clock=True,interrupted=True)
            previous=conn.execute("SELECT result FROM paper_batch WHERE account=? AND session=? AND last_seq=?",
                                  (key,session_id,cursor)).fetchone()
            # Bound the work to replay a prefix of a dense recording.
            boundary=cursor//4096!=rows[-1]["seq"]//4096
            checkpoint=None if not boundary and previous and previous[0]==digest(state) else canonical(state)
        for q in rows:
            check(q["seq"]==cursor+1, "Discontinuous recording",409)
            at = clock()
            reason = apply(state,r,q,at,session)
            cursor += 1
            conn.execute("INSERT INTO paper_evaluation VALUES(?,?,?,?,?)",
                         (key,session_id,cursor,at,reason))
        if rows:
            lease={k:session[k] for k in ("state","heartbeat","deadline","started")}
            conn.execute("INSERT INTO paper_batch VALUES(?,?,?,?,?,?,?)",
                         (key,session_id,rows[0]["seq"],cursor,canonical(lease),checkpoint,digest(state)))
        status = run["status"]
        at = clock()
        changed = False
        if (session["state"]!="RUNNING" or not 0 <= at-session["heartbeat"] <= 45000
                or at >= min(session["deadline"],state["end"])):
            status = "UNPRICED" if book["positions"] else "COMPLETE"
        elif book["halted"]:
            status = "EXITING" if book["positions"] else "HALTED"
        for lane in state["lanes"].values():
            if "pending" in lane and (status!="RUNNING" or at>=lane["pending"]["until"]):
                lane.pop("pending")
                changed = True
        if cursor != run["cursor"] or status != run["status"] or changed:
            conn.execute("UPDATE desk_forward SET cursor=?,state=?,status=?,updated=? WHERE id=?",
                         (cursor,canonical(state),status,at,key))


def replay(key,session,through, *, snapshot=None, final=False):
    """Recompute a committed prefix using frozen decision clocks and recorder leases."""
    with (db.transaction() if snapshot is None else nullcontext(snapshot)) as conn:
        if snapshot is None:
            conn.execute("BEGIN")
        run=conn.execute("SELECT * FROM desk_forward WHERE id=?",(key,)).fetchone()
        check(run,"Unknown account",404)
        if final:
            tail = conn.execute("""SELECT last_seq FROM paper_batch WHERE account=? AND session=?
                                   ORDER BY first_seq DESC LIMIT 1""", (key, session)).fetchone()
            capture = conn.execute("SELECT observations,venue FROM market_capture WHERE id=?", (session,)).fetchone()
            check(tail and capture and through == run["cursor"] == tail[0] <= capture["observations"]
                  and capture["venue"] == json.loads(run["state"])["venue"],
                  "Paper cursor or venue differs from frozen recording", 409)
        rules=pf.Rules.model_validate_json(run["config"])
        batch=conn.execute("""SELECT first_seq FROM paper_batch WHERE account=? AND session=?
            AND checkpoint IS NOT NULL AND first_seq<=? ORDER BY first_seq DESC LIMIT 1""",
            (key,session,through)).fetchone()
        check(batch,"No frozen evaluation evidence",409)
        cursor=batch[0]-1
        state=None
        for part in conn.execute("""SELECT * FROM paper_batch WHERE account=? AND session=?
                AND first_seq BETWEEN ? AND ? ORDER BY first_seq""",(key,session,batch[0],through)):
            check(cursor+1==part["first_seq"],"Missing paper batch",409)
            if part["checkpoint"]:
                state=json.loads(part["checkpoint"])
            lease=json.loads(part["capture"])
            for q in conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty,e.evaluated,e.reason,
                (SELECT max(first_seq) FROM desk_transport t WHERE t.session=q.session AND t.first_seq<=q.seq) transport
                FROM paper_evaluation e JOIN market_quote q USING(session,seq)
                LEFT JOIN desk_book b USING(session,seq)
                WHERE e.account=? AND e.session=? AND e.seq BETWEEN ? AND ? ORDER BY e.seq""",
                (key,session,part["first_seq"],min(through,part["last_seq"]))):
                check(q["seq"]==cursor+1 and apply(state,rules,q,q["evaluated"],lease)==q["reason"],
                      "Evaluation mismatch",409)
                cursor+=1
            if cursor==part["last_seq"]:
                check(digest(state)==part["result"],"Replayed ledger differs",409)
        check(cursor==through,"Incomplete paper prefix",409)
        return dict(account=key,session=session,through=cursor,book=state["book"],
                    **({"observed_minutes": state["observed_minutes"]} if "observed_minutes" in state else {}),
                    traces={s:l.get("trace") for s,l in state["lanes"].items()},decisions={
            symbol:lane.get("result","WARMUP") for symbol,lane in state["lanes"].items()})


def halt(key):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM desk_forward WHERE id=?", (key,)).fetchone()
        check(row, "Unknown paper account",404)
        if row["status"] == "RUNNING":
            state = json.loads(row["state"])
            for lane in state["lanes"].values():
                lane.pop("pending",None)
            state["book"]["halted"] = True
            state["halt_after"] = providers.now()
            conn.execute("UPDATE desk_forward SET state=?,status='EXITING',updated=? WHERE id=?",
                         (canonical(state),state["halt_after"],key))
    return {"id":key}


def marks(state,at):
    rows=[]
    for symbol,pos in state["book"]["positions"].items():
        lane=state["lanes"].get(symbol,{})
        mark=lane.get("mark")
        price=None
        if mark and not lane.get("gap") and 0<=at-mark[0]<5000:
            price=mark[1 if pos["side"]==1 else 2]
        rows.append(dict(symbol=symbol,observed=mark[0] if mark else None,price=price,
                         exposure=pos["quantity"]*price if price else None,
                         gross_unrealized=pos["quantity"]*pos["side"]*(price-pos["entry"]) if price else None))
    return rows


def accounts(venue=None):
    result = []
    for row in db.rows("""SELECT f.* FROM desk_forward f JOIN market_capture c ON c.id=f.session
                          WHERE (? IS NULL OR c.venue=?)
                          ORDER BY f.status IN ('RUNNING','EXITING') DESC, f.created DESC LIMIT 30""",
                       (venue, venue)):
        try:
            state = json.loads(row.pop("state"))
            book = state["book"]
            pf.metrics(book)
            valuation=marks(state,providers.now())
            pf.Rules.model_validate_json(row["config"])
            if not isinstance(state.get("lanes"),dict) or not all(isinstance(l,dict) for l in state["lanes"].values()):
                continue
        except (ValueError,KeyError,TypeError,AttributeError,IndexError):
            # The lock endpoint lists damaged accounts independently.
            continue
        row["session"]=state.get("exit_session",row["session"])
        result.append(dict(row, venue=state.get("venue"), summary=pf.metrics(book),ignored=state.get("ignored",0),
                           pending=[s for s,l in state["lanes"].items() if l.get("pending")],
                           matching_version=state.get("matching_version"),marks=valuation,traces={s:l.get("trace") for s,l in state["lanes"].items()},
                           decisions={s:l.get("result","WARMUP") for s,l in state["lanes"].items()},
                           fills=book["fills"], positions=book["positions"], rules=json.loads(row.pop("config"))))
    return result


async def supervise(stop):
    while not stop.is_set():
        try:
            rows = await owned_thread(db.rows,"SELECT id FROM desk_forward WHERE status IN ('RUNNING','EXITING')")
            for row in rows:
                try:
                    await owned_thread(step,row["id"])
                except Exception:
                    logging.exception("Paper forward step failed for %s",row["id"])
                    await owned_thread(fault,row["id"])
        except Exception:
            logging.exception("Unable to poll paper accounts")
        try:
            await asyncio.wait_for(stop.wait(),.75)
        except TimeoutError:
            pass


def fault(key):
    with db.transaction() as conn:
        conn.execute("UPDATE desk_forward SET status='ERROR' WHERE id=? AND status IN ('RUNNING','EXITING')",(key,))
