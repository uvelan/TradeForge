"""Pre-register one read-only control/challenger pair and replay the pinned studies."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, timedelta, UTC
from hashlib import sha256
from pathlib import Path
import argparse
import json

from research_backend.app import db, midnight_history
from research_backend.app.midnight_market import NY, session_for, stamp
from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_forward import challenge
from research_backend.app.midnight_neighbours import additional, apply_policy, history
from research_backend.app.midnight_quality import Quality
from research_backend.app.midnight_routes import market_for
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEEDS, canonical, require
from scripts.midnight_walk_forward import record


def code_hash():
    folder=Path(__file__).resolve().parents[1]/"research_backend/app"
    files=[folder/("midnight_"+name+".py") for name in (
        "adaptive","calendar","detector","execution","external","forward","history",
        "market","neighbours","normalized","policy","quality","quality_history","reference","versions")]
    files.extend([folder/name for name in ("midnight_rules.json","pivots.py","fvg.py","strategy_midnight.py")])
    files.extend([Path(__file__),Path(__file__).with_name("midnight_prospective.py")])
    return sha256(canonical({f.name:sha256(f.read_bytes()).hexdigest() for f in files}).encode()).hexdigest()


def training(conn,feed):
    row,=conn.execute("""SELECT r.run_id,r.receipt,q.receipt FROM midnight_learning_runs r
        JOIN midnight_quality_runs q USING(run_id) WHERE workflow='adaptive' AND feed=?""",(feed,))
    key=row[0]
    digest=sha256(canonical(tuple(row)).encode())
    for table,cols in (("observations","symbol,day,decision,case_id,side,pattern,features"),
                       ("outcomes","case_id,state,net_r,resolved_at"),
                       ("quality_windows","symbol,day,decision,bucket,outcome"),
                       ("quality_decisions","symbol,day,decision,forecast,filled,resolved,result")):
        for r in conn.execute("SELECT "+cols+" FROM midnight_"+table+" WHERE run_id=? ORDER BY 1,2,3",(key,)):
            digest.update(canonical(tuple(r)).encode()+b"\n")
    return dict(run=key,training_sha256=digest.hexdigest(),end=json.loads(row[1])["pin"]["window"]["end"])


def register(root):
    now=datetime.now(UTC)
    with db.transaction() as conn:
        feeds={b:training(conn,f) for b,f in FEEDS.items()}
    start=max(now.astimezone(NY).date(),max(date.fromisoformat(r["end"]) for r in feeds.values()))+timedelta(days=1)
    while start.weekday()>4:
        start+=timedelta(days=1)
    doc=dict(registered=now.isoformat(),first_session=str(start),code=code_hash(),feeds=feeds,
             pairs=["AUDUSD","GBPUSD"],control="execution",candidate="forward",
             outcomes=["admitted","wins/closed","net_R","max_drawdown_R"],automatic_promotion=False)
    root.mkdir(parents=True,exist_ok=True)
    with (root/"registration.json").open("x") as f:
        f.write(canonical(doc))
    print(doc["first_session"],doc["code"])


def checked(root,broker):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==code_hash(),"Source drift. Register a fresh comparison.")
    with db.transaction() as conn:
        require(training(conn,FEEDS[broker])==doc["feeds"][broker],"Training inputs changed")
    pin,cal=next((p,c) for p,c in midnight_history.local_runs() if p["id"]==doc["feeds"][broker]["run"])
    return doc,pin,cal


def compare(symbol,day,q,m,prev,rules,cal,past,model):
    cfg=rules["variants"]["adaptive"]
    close=stamp(day,5)
    args=symbol,day,m,q,prev,cfg,rules
    base,coverage=detect(*args,"adaptive",close+60,cal)
    extra=additional(*args,close+60,cal,base)
    control=model.apply(apply_policy(base,extra,past,day),q,cfg)
    challenger=challenge(deepcopy(control),(*args,close+60,cal),past,model)
    result=dict(symbol=symbol,day=str(day),complete=coverage["first_missing"] is None)
    old={c["decision"]:c for c in control}
    require(len({c["decision"] for c in challenger})==len(challenger),"Duplicate decision")
    for c in challenger:
        b=old.get(c["decision"])
        if b:
            require(b["id"]==c["id"] and b["plan"]==c["plan"],"Repriced control")
            if b["events"][-1]["state"]!="qualified":
                require(c["events"]==b["events"],"Reactivated rejection")
        if c["events"][-1]["state"]=="qualified":
            p=c["plan"]
            require(not c["quality"]["veto"] and not c["learning"]["veto"]
                    and all(x=="PASS" for x in c["gates"].values())
                    and 0<p["risk"]<=cfg["maximum_risk_points"]
                    and p["size"]["risk_usd"]<=cfg["risk_fraction"]*cfg["equity_usd"]
                    and p["spread_risk"]<=cfg["spread_max_risk_fraction"]
                    and cfg["minimum_R"]<=p["planned_R"]<=cfg["target_cap_R"],"Unsafe admission")
    for key,cases in (("execution",control),("forward",challenger)):
        simulate(cases,q,m,close,close+60,rules,cfg,cal)
        result[key]=[dict(record(c),discovery=c.get("discovery"),quality=c.get("quality")) for c in cases]
    return result


def batch(root,broker):
    doc,pin,cal=checked(root,broker)
    rules=rules_for("adaptive")
    first,last=(date.fromisoformat(pin["window"][k]) for k in ("start","end"))
    folder=midnight_history.archive_for(pin)
    run=pin["id"]
    out=root/broker
    out.mkdir(exist_ok=False)
    with (out/"historical.jsonl").open("xb") as dest:
        for symbol in doc["pairs"]:
            market=market_for(folder,symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
            with db.transaction() as conn:
                samples=history(conn,pin,symbol,last+timedelta(days=1),rules)
                model=Quality()
                quality=defaultdict(list)
                expected=defaultdict(dict)
                attempts=defaultdict(list)
                for day,bucket,label,n in conn.execute("""SELECT day,bucket,outcome,count(*) FROM midnight_quality_windows
                        WHERE run_id=? AND symbol=? AND day<>? GROUP BY day,bucket,outcome ORDER BY day""",
                        (run,symbol,rules["reference"])):
                    if day<str(first):
                        model.observe(bucket,label,n)
                    else:
                        quality[day].append((bucket,label,n))
                for day,case,raw,forecast,filled,end in conn.execute("""SELECT day,case_id,result,forecast,filled,resolved
                        FROM midnight_quality_decisions WHERE run_id=? AND symbol=? ORDER BY decision""",(run,symbol)):
                    expected[day][case]=json.loads(raw)
                    if filled is not None and day!=rules["reference"]:
                        require(end<stamp(date.fromisoformat(day)+timedelta(days=1)),"Late training label")
                        attempts[day].append((json.loads(forecast)["coords"],filled))
            for i in range((last-first).days+1):
                day=first+timedelta(days=i)
                if day.weekday()>4:
                    continue
                d=str(day)
                result=compare(symbol,day,*session_for(market,day,"adaptive"),rules,cal,samples,model)
                comparison={c["case"]:{k:v for k,v in c.items() if k not in ("quality","discovery")}
                            for c in result["execution"]}
                require(comparison==expected.pop(d,{}),f"Control drift {symbol} {d}")
                dest.write((canonical(result)+"\n").encode())
                for entry in quality[d]:
                    model.observe(*entry)
                model.attempts.extend(attempts[d])
            require(not expected,"Missing sessions")
            print(broker,symbol,flush=True)
    receipt=dict(registration=sha256(canonical(doc).encode()).hexdigest(),pin=run,
                 sha256=sha256((out/"historical.jsonl").read_bytes()).hexdigest())
    (out/"receipt.json").write_text(canonical(receipt))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("action",choices=["register",*FEEDS])
    a=cli.parse_args()
    if a.action=="register":
        register(a.root)
    else:
        batch(a.root,a.action)
