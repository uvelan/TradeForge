"""Immutable Phase 8 comparisons. Only earlier resolved controls update the setup evidence."""
import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, UTC
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_calendar import load_calendar
from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import Market, session_for, stamp, NY
from research_backend.app.midnight_neighbours import additional, apply_policy, history
from research_backend.app.midnight_quality_history import model_before
from research_backend.app.midnight_regime import Memory, apply_regime
from research_backend.app.midnight_routes import market_for
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_continuation import digest, fingerprint, training_inputs
from scripts.midnight_forward import training
from scripts.midnight_learning import canonical, require, FEEDS
from scripts.midnight_prospective import next_day
from scripts.midnight_walk_forward import record


def signature():
    core=Path(__file__).resolve().parents[1]/"research_backend/app/midnight_regime.py"
    return sha256((fingerprint()+digest(core)+digest(Path(__file__))).encode()).hexdigest()


def register(root):
    with db.transaction() as conn:
        feeds={b:training(conn,f) for b,f in FEEDS.items()}
    now=datetime.now(UTC)
    first=max(now.astimezone(NY).date(),max(date.fromisoformat(f["end"]) for f in feeds.values()))+timedelta(days=1)
    while first.weekday()>4:
        first+=timedelta(days=1)
    doc=dict(registered=now.isoformat(),first_session=str(first),feeds=feeds,code=signature(),
             pairs=rules_for("adaptive")["pairs"],control="execution",candidate="regime",
             automatic_promotion=False,learning_source="resolved earlier control sessions")
    root.mkdir(parents=True,exist_ok=True)
    with (root/"registration.json").open("x") as f:
        f.write(canonical(doc))
    print(first,doc["code"])


def checked(root,broker):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==signature(),"Changed Phase 8 code")
    with db.transaction() as conn:
        require(training(conn,FEEDS[broker])==doc["feeds"][broker],"Changed study inputs")
    pin,cal=next((p,c) for p,c in midnight_history.local_runs() if p["id"]==doc["feeds"][broker]["run"])
    return doc,pin,cal


def result(case):
    final=case["events"][-1]
    return dict(state=final["state"],reason=final.get("reason"),net_r=final.get("net_R"),
                resolved=final["at"],placed=any(x["state"]=="order" for x in case["events"]),
                filled=any(x["state"]=="filled" for x in case["events"]))


def replay(market,day,rules,cal,past,model,memory):
    q,m,prev=session_for(market,day,"adaptive")
    cfg=rules["variants"]["adaptive"]
    end=stamp(day,5)
    args=market.symbol,day,m,q,prev,cfg,rules
    base,cov=detect(*args,"adaptive",end+60,cal)
    extra=additional(*args,end+60,cal,base)
    ctrl=model.apply(apply_policy(base,extra,past,day),q,cfg)
    shadow=apply_regime(deepcopy(ctrl),market,day,m,q,cfg,memory)
    for original,c in zip(ctrl,shadow,strict=True):
        require(original["id"]==c["id"] and original["plan"]==c["plan"],"Repriced control")
        if original["events"][-1]["state"]!="qualified":
            require(original["events"]==c["events"],"Reactivated rejection")
        if c["events"][-1]["state"]=="qualified":
            p=c["plan"]
            require(all(g=="PASS" for g in c["gates"].values()) and not c["quality"]["veto"]
                    and not c["learning"]["veto"] and p["spread_risk"]<=cfg["spread_max_risk_fraction"]
                    and p["size"]["risk_usd"]<=cfg["risk_fraction"]*cfg["equity_usd"]
                    and cfg["minimum_R"]<=p["planned_R"]<=cfg["target_cap_R"]
                    and 0<p["risk"]<=cfg["maximum_risk_points"],"Unsafe admission")
    for group in (ctrl,shadow):
        simulate(group,q,m,end,end+60,rules,cfg,cal)
    cases=[dict(case=c["id"],decision=c["decision"],side=c["branch"],pattern=c["pattern"],
                environment=c["regime"],control=result(b),regime=result(c)) for b,c in zip(ctrl,shadow,strict=True)]
    return dict(run=memory.run,symbol=market.symbol,day=str(day),complete=cov["first_missing"] is None,
                partition=market.parts[str(day)].get("sha256"),cases=cases),[record(c) for c in ctrl]


def batch(root,broker):
    doc,pin,cal=checked(root,broker)
    rules=rules_for("adaptive")
    first,last=(date.fromisoformat(pin["window"][k]) for k in ("start","end"))
    folder=midnight_history.archive_for(pin)
    out=root/broker
    out.mkdir(exist_ok=False)
    ledger=out/"historical.jsonl"
    with ledger.open("xb") as dest:
        for symbol in doc["pairs"]:
            market=market_for(folder,symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
            with db.transaction() as conn:
                past,model,daily,attempts,expected=training_inputs(conn,pin,symbol,rules,first,last)
            memory=Memory(pin["id"],symbol,rules["reference"])
            for i in range((last-first).days+1):
                day=first+timedelta(days=i)
                if day.weekday()>4:
                    continue
                d=str(day)
                session,ctrl=replay(market,day,rules,cal,past,model,memory)
                require({c["case"]:c for c in ctrl}==expected.pop(d,{}),f"Phase 5 drift {symbol} {d}")
                dest.write((canonical(session)+"\n").encode())
                memory.observe(session)
                for entry in daily[d]:
                    model.observe(*entry)
                model.attempts.extend(attempts[d])
            require(not expected,"Missing sessions")
            print(broker,symbol,flush=True)
    receipt=dict(run=pin["id"],registration=digest(root/"registration.json"),ledger=digest(ledger))
    (out/"receipt.json").write_text(canonical(receipt))


def read_study(root,broker):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==signature(),"Changed code")
    folder=root/broker
    receipt=json.loads((folder/"receipt.json").read_bytes())
    data=(folder/"historical.jsonl").read_bytes()
    run=doc["feeds"][broker]["run"]
    require(receipt==dict(run=run,registration=digest(root/"registration.json"),
                         ledger=sha256(data).hexdigest()),"Changed historical results")
    directory=root/"prospective"/broker
    upcoming,chain=next_day(directory,doc)
    future=[]
    for path in sorted(directory.glob("*.json")):
        row=json.loads(path.read_bytes())
        require(path.stem==row["day"] and doc["first_session"]<=row["day"]<str(upcoming)
                and row["broker"]==broker and [s["symbol"] for s in row["sessions"]]==doc["pairs"]
                and all(s["day"]==row["day"] and s["run"]==run for s in row["sessions"]),
                "Unverified forward result")
        future.extend(row["sessions"])
    return [json.loads(line) for line in data.splitlines()],future,upcoming,chain


def rebuild(rows,run,symbol,day):
    memory=Memory(run,symbol,rules_for("adaptive")["reference"])
    for session in rows:
        if session["symbol"]==symbol and session["day"]<str(day):
            memory.observe(session)
    return memory


def advance(root,broker,source):
    """Consume the next independently scored source day exactly once for both pairs."""
    doc,pin,_=checked(root,broker)
    historical,future,day,chain=read_study(root,broker)
    now=datetime.now(UTC)
    if now.timestamp()<stamp(day,5)+60:
        return "awaiting close"
    directory=source/"prospective"/broker
    entry=directory/f"{day}.json"
    if not entry.exists():
        return "awaiting verified capture"
    registration=json.loads((source/"registration.json").read_bytes())
    require(registration["feeds"][broker]==doc["feeds"][broker] and
            next_day(directory,registration)[0]>day,"Unregistered source")
    control=json.loads(entry.read_bytes())
    require(control["broker"]==broker and control["day"]==str(day),"Mismatched capture")
    manifest=next((p for p in (source/"captures"/broker).glob("*/ticks/manifest.json")
                   if digest(p)==control["quotes"]),None)
    require(manifest is not None,"Missing archive")
    archive=json.loads(manifest.read_bytes())
    require(midnight_history.comparison_feed(archive)==FEEDS[broker],"Wrong source feed")
    cal=load_calendar(midnight_history.HISTORY/broker/"calendar.json")
    require(cal.digest==control["calendar"],"Changed calendar")
    rules=rules_for("adaptive")
    frozen=date.fromisoformat(doc["first_session"])
    sessions=[]
    for symbol,ref in zip(doc["pairs"],control["sessions"],strict=True):
        require(ref["symbol"]==symbol and ref["day"]==str(day),"Wrong session")
        market=Market(manifest.parent,archive,symbol,rollover=True,verified_minutes={
            f"{symbol}/{day}":dict(status="ticks_only",extra=[])})
        require(market.parts[str(day)]["sha256"]==ref["partition"],"Changed quotes")
        q,_=market.load(day)
        require(len(q) and q[0,0]<=stamp(day)*1000+60000 and q[-1,0]>=(stamp(day,5)+60)*1000
                and (q[:,1]>0).all() and (q[:,2]>=q[:,1]).all() and (q[1:,0]>=q[:-1,0]).all(),
                "Invalid session data")
        with db.transaction() as conn:
            past=history(conn,pin,symbol,frozen,rules)
            model=model_before(conn,pin["id"],symbol,frozen,rules["reference"])
        memory=rebuild(historical+future,pin["id"],symbol,day)
        session,ctrl=replay(market,day,rules,cal,past,model,memory)
        expected=[{k:v for k,v in c.items() if k not in ("discovery","quality")} for c in ref["execution"]]
        require(expected==ctrl,"Forward control drift")
        sessions.append(session)
    dest=root/"prospective"/broker
    dest.mkdir(exist_ok=True,parents=True)
    payload=canonical(dict(previous=chain,day=str(day),broker=broker,scored=now.isoformat(),
                           capture=digest(entry),sessions=sessions))
    # Publish both complete pair results together and never overwrite an existing day.
    from tempfile import NamedTemporaryFile
    import os
    with NamedTemporaryFile(mode="w",dir=dest,delete=False) as pending:
        pending.write(payload)
    try:
        os.link(pending.name,dest/entry.name)
    finally:
        Path(pending.name).unlink()
    return "scored"


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("action",choices=["register",*FEEDS])
    cli.add_argument("--source",type=Path)
    a=cli.parse_args()
    if a.action=="register":
        register(a.root)
    elif a.source:
        print(advance(a.root,a.action,a.source))
    else:
        batch(a.root,a.action)
