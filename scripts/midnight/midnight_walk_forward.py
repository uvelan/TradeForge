"""Walk forward on the same pinned ticks with baseline, learned veto and expanded discovery."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import session_for, stamp
from research_backend.app.midnight_neighbours import additional, apply_policy, history
from research_backend.app.midnight_routes import market_for
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEEDS, FEATURES, canonical, require


def outcomes(cases):
    return {c["id"]:(c["events"][-1]["state"],c["events"][-1].get("net_R"),
                     canonical({k:c[k] for k in FEATURES if k in c})) for c in cases}


def record(case):
    last = case["events"][-1]
    return dict(case=case["id"], side=case["branch"], pattern=case["pattern"], decision=case["decision"],
                state=last["state"], reason=last.get("reason"), net_r=last.get("net_R"),
                score=case.get("learning"), gates=case["gates"], plan=case["plan"],
                execution=[e for e in case["events"] if e["at"]>=case["decision"]])


def backtest(broker, out, *, quality=False):
    feed = FEEDS[broker]
    rules = rules_for("adaptive")
    cfg = rules["variants"]["adaptive"]
    with db.transaction() as conn:
        run, = conn.execute("SELECT run_id,receipt FROM midnight_learning_runs WHERE workflow='adaptive' AND feed=?", (feed,))
        pin,cal = next((p,cal) for p,cal in midnight_history.local_runs() if p["id"]==run["run_id"])
        require(pin==json.loads(run["receipt"])["pin"], "Invalid learning provenance")
        root = midnight_history.archive_for(pin)
        first,last = (date.fromisoformat(pin["window"][k]) for k in ("start","end"))
        samples = {s:history(conn,pin,s,last+timedelta(days=1),rules) for s in rules["pairs"]}
        expected = {}
        for r in conn.execute("""SELECT symbol,day,case_id,state,net_r,features FROM midnight_observations
                         JOIN midnight_outcomes USING(run_id,case_id) WHERE run_id=?""",(pin["id"],)):
            expected.setdefault((r["symbol"],r["day"]),{})[r["case_id"]] = (r["state"],r["net_r"],r["features"])
    out.mkdir(parents=True,exist_ok=False)
    from scripts.midnight_quality_study import Study
    study = Study(out,feed,cfg,rules,first) if quality else None
    counts = Counter()
    with (out/"sessions.jsonl").open("xb") as dest:
        for symbol in rules["pairs"]:
            market = market_for(root,symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
            if study:
                study.start(market)
            for offset in range((last-first).days+1):
                day = first+timedelta(days=offset)
                if day.weekday()>4:
                    continue
                q,m,prev = session_for(market,day,"adaptive")
                close = stamp(day,5)
                args = symbol,day,m,q,prev,cfg,rules
                base,coverage = detect(*args,"adaptive",close+60,cal)
                more = additional(*args,close+60,cal,base)
                veto = apply_policy(deepcopy(base),[],samples[symbol],day)
                learned = apply_policy(deepcopy(base),more,samples[symbol],day)
                result = dict(symbol=symbol,day=str(day),feed=feed,complete=coverage["first_missing"] is None,
                              partition=market.parts[str(day)].get("sha256"),example=str(day)==rules["reference"])
                allowed = {c["id"] for c in base+more if c["events"][-1]["state"]=="qualified"}
                policies = [("baseline",base),("filtered",veto),("learned",learned)]
                if study:
                    execution = study.model.apply(deepcopy(learned),q,cfg)
                    policies.append(("execution",execution))
                for name,cases in policies:
                    simulate(cases,q,m,close,close+60,rules,cfg,cal)
                    for c in cases:
                        if c["events"][-1]["state"]!="rejected":
                            p=c["plan"]
                            require(c["id"] in allowed and all(g=="PASS" for g in c["gates"].values())
                                    and p["size"]["risk_usd"]<=cfg["risk_fraction"]*cfg["equity_usd"]
                                    and cfg["minimum_R"]<=p["planned_R"]<=cfg["target_cap_R"]
                                    and 0<p["risk"]<=cfg["maximum_risk_points"]
                                    and p["spread_risk"]<=cfg["spread_max_risk_fraction"], "Risk violation")
                        counts[symbol,name,c["events"][-1]["state"]] += 1
                    result[name]=[record(c) for c in cases]
                if study:
                    for row,case in zip(result["execution"],execution,strict=True):
                        row["quality"]=case.get("quality")
                    study.finish(q,day,market.parts[str(day)],learned,execution)
                require(outcomes(base)==expected.pop((symbol,str(day)),{}), f"Baseline mismatch {symbol} {day}")
                dest.write((canonical(result)+"\n").encode())
            print(feed,symbol,flush=True)
    require(not expected, "Missing archived decisions")
    receipt = dict(pin=pin, sha256=sha256((out/"sessions.jsonl").read_bytes()).hexdigest(),
                   learner_sha256=sha256(Path("research_backend/app/midnight_neighbours.py").read_bytes()).hexdigest(),
                   counts={"/".join(k):v for k,v in counts.items()})
    if study:
        receipt["quality"]=study.receipt()
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2))
    print(receipt["counts"],flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("broker",choices=FEEDS)
    cli.add_argument("out",type=Path)
    cli.add_argument("--quality",action="store_true")
    args=cli.parse_args()
    backtest(args.broker,args.out/args.broker,quality=args.quality)
