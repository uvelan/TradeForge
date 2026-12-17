"""Independent Phase 7 registration, chronological replay and post-close scoring."""
import argparse
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict
from datetime import date, datetime, timedelta, UTC
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_calendar import load_calendar
from research_backend.app.midnight_continuation import Observation, observe, select
from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import Market, NY, session_for, stamp
from research_backend.app.midnight_neighbours import additional, apply_policy, history
from research_backend.app.midnight_quality import Quality
from research_backend.app.midnight_quality_history import model_before
from research_backend.app.midnight_routes import market_for
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_cohort import identity
from scripts.midnight_forward import training
from scripts.midnight_learning import FEEDS,require,canonical
from scripts.midnight_walk_forward import record
from scripts.midnight_prospective import next_day


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fingerprint():
    model=Path(__file__).resolve().parents[1]/"research_backend/app/midnight_continuation.py"
    return sha256((identity()+digest(model)+digest(Path(__file__))).encode()).hexdigest()


def register(root):
    with db.transaction() as conn:
        feeds={b:training(conn,f) for b,f in FEEDS.items()}
    now=datetime.now(UTC)
    first=max(now.astimezone(NY).date(),max(date.fromisoformat(f["end"]) for f in feeds.values()))+timedelta(days=1)
    while first.weekday()>4:
        first+=timedelta(days=1)
    doc=dict(registered=now.isoformat(),first_session=str(first),feeds=feeds,code=fingerprint(),
             control="execution",candidate="continuation",pairs=["AUDUSD","GBPUSD"],
             objective=["net_R","wins/closed","admitted","max_drawdown_R"],automatic_promotion=False)
    root.mkdir(parents=True,exist_ok=True)
    with (root/"registration.json").open("x") as f:
        f.write(canonical(doc))
    print(first,doc["code"])


def checked(root,broker):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==fingerprint(),"Phase 7 source changed")
    with db.transaction() as conn:
        require(doc["feeds"][broker]==training(conn,FEEDS[broker]),"Training ledger changed")
    pin,cal=next((p,c) for p,c in midnight_history.local_runs() if p["id"]==doc["feeds"][broker]["run"])
    return doc,pin,cal


def replay(symbol,day,q,m,prev,rules,cal,past,model,rows):
    cfg=rules["variants"]["adaptive"]
    end=stamp(day,5)
    args=symbol,day,m,q,prev,cfg,rules
    base,cov=detect(*args,"adaptive",end+60,cal)
    extra=additional(*args,end+60,cal,base)
    ctrl=model.apply(apply_policy(base,extra,past,day),q,cfg)
    challenger=select(deepcopy(ctrl),(*args,end+60,cal),past,model,rows)
    old={c["decision"]:c for c in ctrl}
    require(len({c["decision"] for c in challenger})==len(challenger),"Duplicate slot")
    for c in challenger:
        b=old.get(c["decision"])
        if b:
            require(c["id"]==b["id"] and c["plan"]==b["plan"],"Changed plan")
            if b["events"][-1]["state"]!="qualified":
                require(c["events"]==b["events"],"Revived blocked setup")
        if c["events"][-1]["state"]=="qualified":
            p=c["plan"]
            require(all(v=="PASS" for v in c["gates"].values()) and not c["quality"]["veto"]
                    and not c["learning"]["veto"] and 0<p["risk"]<=cfg["maximum_risk_points"]
                    and cfg["minimum_R"]<=p["planned_R"]<=cfg["target_cap_R"]
                    and p["spread_risk"]<=cfg["spread_max_risk_fraction"]
                    and p["size"]["risk_usd"]<=cfg["risk_fraction"]*cfg["equity_usd"]
                    and (b is not None or c["forecast"]["above_average"]),"Unsafe order")
    result=dict(day=str(day),symbol=symbol,complete=cov["first_missing"] is None)
    for name,cases in (("execution",ctrl),("continuation",challenger)):
        simulate(cases,q,m,end,end+60,rules,cfg,cal)
        result[name]=[record(c) if name=="execution" else
                      dict(record(c),forecast=c.get("forecast"),discovery=c.get("discovery")) for c in cases]
    return result


def training_inputs(conn,pin,symbol,rules,first,last):
    run=pin["id"]
    past=history(conn,pin,symbol,last+timedelta(days=1),rules)
    model=Quality()
    daily=defaultdict(list)
    attempts=defaultdict(list)
    expected=defaultdict(dict)
    for d,bucket,label,n in conn.execute("""SELECT day,bucket,outcome,count(*) FROM midnight_quality_windows
           WHERE run_id=? AND symbol=? AND day<>? GROUP BY day,bucket,outcome ORDER BY day""",
           (run,symbol,rules["reference"])):
        if d<str(first):
            model.observe(bucket,label,n)
        else:
            daily[d].append((bucket,label,n))
    for d,key,raw,f,filled,end in conn.execute("""SELECT day,case_id,result,forecast,filled,resolved
           FROM midnight_quality_decisions WHERE run_id=? AND symbol=? ORDER BY decision""",(run,symbol)):
        expected[d][key]=json.loads(raw)
        if filled is not None and d!=rules["reference"]:
            require(end<stamp(date.fromisoformat(d)+timedelta(days=1)),"Late outcome")
            attempts[d].append((json.loads(f)["coords"],filled))
    return past,model,daily,attempts,expected


def batch(root,broker):
    doc,pin,cal=checked(root,broker)
    rules=rules_for("adaptive")
    first,last=(date.fromisoformat(pin["window"][k]) for k in ("start","end"))
    folder=midnight_history.archive_for(pin)
    out=root/broker
    out.mkdir(exist_ok=False)
    ledger=out/"historical.jsonl"
    labels=out/"observations.jsonl"
    with ledger.open("xb") as dest,labels.open("xb") as data:
        for symbol in doc["pairs"]:
            market=market_for(folder,symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
            with db.transaction() as conn:
                past,model,daily,attempts,expected=training_inputs(conn,pin,symbol,rules,first,last)
            rows=[]
            for i in range((last-first).days+1):
                day=first+timedelta(days=i)
                if day.weekday()>4:
                    continue
                d=str(day)
                q,m,prev=session_for(market,day,"adaptive")
                result=replay(symbol,day,q,m,prev,rules,cal,past,model,rows)
                require({c["case"]:c for c in result["execution"]}==expected.pop(d,{}),
                        f"Control drift {symbol} {day}")
                dest.write((canonical(result)+"\n").encode())
                # Label only after both policy simulations, and never train on
                # the screenshot session or shadow-only proposals.
                if d!=rules["reference"]:
                    for c in result["execution"]:
                        obs=observe(q,m,day,c["decision"],c["side"],c["plan"],rules["variants"]["adaptive"])
                        if obs:
                            rows.append(obs)
                            data.write((canonical(dict(symbol=symbol,case=c["case"],**asdict(obs)))+"\n").encode())
                for x in daily[d]:
                    model.observe(*x)
                model.attempts.extend(attempts[d])
            require(not expected,"Unmatched control sessions")
            print(broker,symbol,len(rows),flush=True)
    receipt=dict(run=pin["id"],registration=digest(root/"registration.json"),
                 ledger=digest(ledger),observations=digest(labels))
    (out/"receipt.json").write_text(canonical(receipt))


def read_rows(root,broker,run,symbol,before):
    folder=root/broker
    receipt=json.loads((folder/"receipt.json").read_bytes())
    require(receipt["run"]==run and receipt["registration"]==digest(root/"registration.json")
            and json.loads((root/"registration.json").read_bytes())["code"]==fingerprint(),"Wrong study")
    raw=(folder/"observations.jsonl").read_bytes()
    require(sha256(raw).hexdigest()==receipt["observations"],"Changed observations")
    rows=[]
    for line in raw.splitlines():
        item=json.loads(line)
        if item.pop("symbol")==symbol and item["day"]<str(before) and item["resolved"]<stamp(before):
            item.pop("case")
            rows.append(Observation(**item))
    return rows


def prospective(root,broker,previous):
    doc,pin,_=checked(root,broker)
    directory=root/"prospective"/broker
    day,chain=next_day(directory,doc)
    now=datetime.now(UTC)
    if now.timestamp()<stamp(day,5)+60:
        return "awaiting close"
    receipt=previous/"prospective"/broker/(str(day)+".json")
    if not receipt.is_file():
        return "awaiting verified capture"
    control=json.loads(receipt.read_bytes())
    require(control["day"]==str(day) and control["broker"]==broker,"Mismatched capture")
    source=next((p for p in (previous/"captures"/broker).glob("*/ticks/manifest.json")
                 if digest(p)==control["quotes"]),None)
    require(source is not None,"Capture archive unavailable")
    manifest=json.loads(source.read_bytes())
    require(midnight_history.comparison_feed(manifest)==FEEDS[broker],"Wrong broker")
    cal=load_calendar(midnight_history.HISTORY/broker/"calendar.json")
    require(cal.digest==control["calendar"],"Calendar drift")
    rules=rules_for("adaptive")
    frozen=date.fromisoformat(doc["first_session"])
    sessions=[]
    for symbol,ref in zip(doc["pairs"],control["sessions"],strict=True):
        require(ref["symbol"]==symbol and ref["day"]==str(day),"Wrong session")
        market=Market(source.parent,manifest,symbol,rollover=True,verified_minutes={
            f"{symbol}/{day}":dict(status="ticks_only",extra=[])})
        require(market.parts[str(day)]["sha256"]==ref["partition"],"Changed ticks")
        q,m,prev=session_for(market,day,"adaptive")
        require(len(q)>0 and q[-1,0]>=(stamp(day,5)+60)*1000 and q[0,0]<=stamp(day)*1000+60000
                and (q[:,1]>0).all() and (q[:,2]>=q[:,1]).all() and (q[1:,0]>=q[:-1,0]).all(),
                "Invalid capture")
        with db.transaction() as conn:
            samples=history(conn,pin,symbol,frozen,rules)
            model=model_before(conn,pin["id"],symbol,frozen,rules["reference"])
        rows=read_rows(root,broker,pin["id"],symbol,frozen)
        result=replay(symbol,day,q,m,prev,rules,cal,samples,model,rows)
        expected=[{k:v for k,v in c.items() if k not in ("quality","discovery")} for c in ref["execution"]]
        require(result["execution"]==expected,"Independent control drift")
        sessions.append(result)
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/f"{day}.json").open("x") as f:
        f.write(canonical(dict(previous=chain,day=str(day),broker=broker,capture=digest(receipt),
                               scored=now.isoformat(),sessions=sessions)))
    return "scored"


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("action",choices=["register",*FEEDS])
    cli.add_argument("--capture-root",type=Path)
    a=cli.parse_args()
    if a.action=="register":
        register(a.root)
    elif a.capture_root:
        print(prospective(a.root,a.action,a.capture_root))
    else:
        batch(a.root,a.action)
