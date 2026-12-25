"""Paired sensitivity study. Resimulate every session with a potential order."""
import argparse
from datetime import date, datetime, UTC
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db
from research_backend.app.midnight_cohort import compare_spread
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import stamp, session_for
from research_backend.app.midnight_neighbours import history
from research_backend.app.midnight_quality_history import model_before
from research_backend.app.midnight_routes import frame
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_forward import checked, code_hash
from scripts.midnight_learning import canonical, require, FEEDS
from scripts.midnight_walk_forward import record


def identity():
    sources=[Path(__file__),Path("research_backend/app/midnight_cohort.py"),Path("research_backend/app/midnight_routes.py")]
    return sha256(code_hash().encode()+b"".join(p.read_bytes() for p in sources)).hexdigest()


def register(root):
    first=json.loads((root/"registration.json").read_bytes())
    with (root/"spread.json").open("x") as f:
        f.write(canonical(dict(registered=datetime.now(UTC).isoformat(),primary=first,code=identity())))


def eligible(row):
    return row["state"]!="rejected" or row["reason"] in ("BREAK_NOT_HELD","SWEEP_ALREADY_USED")


def replay(symbol,day,run,cal,source=None):
    rules=rules_for("adaptive")
    cfg=rules["variants"]["adaptive"]
    end=stamp(day,5)
    with db.transaction() as conn:
        past=history(conn,run,symbol,day,rules)
        model=model_before(conn,run["id"],symbol,day,rules["reference"])
    if source is None:
        q,m,ctrl,_,part,_=frame(symbol,day,"adaptive",end+60,cal,run,policy="execution")
        from research_backend.app.midnight_routes import market_for
        from research_backend.app.midnight_history import archive_for
        market=market_for(archive_for(run),symbol,True,run["quote_manifest_sha256"],run["m1_sha256"])
        _,_,prev=session_for(market,day,"adaptive")
    else:
        from research_backend.app.midnight_detector import detect
        from research_backend.app.midnight_neighbours import additional,apply_policy
        q,m,prev=source
        args=symbol,day,m,q,prev,cfg,rules
        base,_=detect(*args,"adaptive",end+60,cal)
        extra=additional(*args,end+60,cal,base)
        ctrl=model.apply(apply_policy(base,extra,past,day),q,cfg)
    cases=compare_spread(ctrl,(symbol,day,m,q,prev,cfg,rules,end+60,cal),past,model)
    simulate(cases,q,m,end,end+60,rules,cfg,cal)
    return [dict(record(c),cohort=c.get("cohort")) for c in cases]


def batch(root,broker):
    arm=json.loads((root/"spread.json").read_bytes())
    doc,pin,cal=checked(root,broker)
    require(arm["primary"]==doc and arm["code"]==identity(),"Unregistered study")
    folder=root/broker
    data=(folder/"historical.jsonl").read_bytes()
    require(sha256(data).hexdigest()==json.loads((folder/"receipt.json").read_bytes())["sha256"],"Ledger drift")
    output=folder/"spread.jsonl"
    with output.open("xb") as f:
        for line in data.splitlines():
            s=json.loads(line)
            rows=s["forward"]
            # Only the final candle filter differs. A session with no candidate
            # passing the common gates cannot undergo any change in execution.
            if any(eligible(c) for c in rows):
                rows=replay(s["symbol"],date.fromisoformat(s["day"]),pin,cal)
                require(len(rows)==len(s["forward"]),"Changed discovery")
                for prev,c in zip(s["forward"],rows,strict=True):
                    require(c["case"]==prev["case"] and c["plan"]==prev["plan"],"Changed plan")
                    if not eligible(prev):
                        require(c["state"]==prev["state"] and c["reason"]==prev["reason"],"Reactivated veto")
                    if c["state"]!="rejected":
                        require(all(g=="PASS" for g in c["gates"].values()),"Gate failure")
            f.write((canonical(dict(day=s["day"],symbol=s["symbol"],spread=rows))+"\n").encode())
    (folder/"spread.sha256").write_text(sha256(output.read_bytes()).hexdigest())
    print(broker,"complete")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("action",choices=["register",*FEEDS])
    a=cli.parse_args()
    if a.action=="register":
        register(a.root)
    else:
        batch(a.root,a.action)
