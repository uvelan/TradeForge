"""Verify Phase 5 ledgers, reconstruct predictions and import all three feeds atomically."""
import argparse
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import db, midnight_history
from research_backend.app.midnight_market import stamp
from research_backend.app.midnight_quality import Quality
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEEDS, canonical, require


def verified(root, broker, prior):
    directory = root/broker
    receipt=json.loads((directory/"receipt.json").read_bytes())
    pin=receipt["pin"]
    run=pin["id"]
    feed=FEEDS[broker]
    require(pin["workflow"]=="adaptive" and pin.get("quote_feed",midnight_history.DEMO)==feed
            and any(p==pin for p,_ in midnight_history.local_runs()),"Wrong policy or broker")
    def checked(path, digest):
        raw=path.read_bytes()
        require(sha256(raw).hexdigest()==digest,"Changed "+str(path))
        return raw
    q=receipt["quality"]
    checked(Path("research_backend/app/midnight_quality.py"),q["policy_sha256"])
    checked(Path("research_backend/app/midnight_neighbours.py"),receipt["learner_sha256"])
    warm=json.loads(checked(root/"warmup"/broker/"manifest.json",q["warmup_sha256"]))
    require(midnight_history.comparison_feed(warm)==feed,"Wrong supplement")
    source=json.loads(checked(midnight_history.archive_for(pin)/"manifest.json",pin["quote_manifest_sha256"]))
    parts={(p["symbol"],p["day"]):p.get("sha256") for p in warm["partitions"]+source["partitions"]}
    windows=iter(checked(directory/"windows.jsonl",q["windows_sha256"]).splitlines())
    ledger=iter(checked(directory/"sessions.jsonl",receipt["sha256"]).splitlines())
    old=json.loads((prior/broker/"receipt.json").read_bytes())
    require(old["pin"]==pin,"Control study mismatch")
    controls=iter(checked(prior/broker/"sessions.jsonl",old["sha256"]).splitlines())
    rules=rules_for("adaptive")
    first,last=(date.fromisoformat(pin["window"][k]) for k in ("start","end"))
    rows,decisions=[],[]
    for symbol in rules["pairs"]:
        model=Quality()
        day=date(2020,12,1)
        while day<=last:
            if day.weekday()<5:
                s,d,partition,obs=json.loads(next(windows))
                require((s,d,partition)==(symbol,str(day),parts[symbol,str(day)]) and (partition or not obs),
                        "Window provenance mismatch")
                by_time={o[0]:o for o in obs}
                require(len(by_time)==len(obs) and all(t in range(stamp(day,2),stamp(day,5),180)
                                                       for t in by_time),"Invalid window time")
                rows.extend((run,s,d,*o) for o in obs)
                new=[]
                if day>=first:
                    session=json.loads(next(ledger))
                    old_session=json.loads(next(controls))
                    require(session["feed"]==feed,
                            "Unexpected broker")
                    policy=session.pop("execution")
                    require(session==old_session and (session["symbol"],session["day"],session["partition"])==(s,d,partition),
                            "Control drift at "+d)
                    for c,e in zip(session["learned"],policy,strict=True):
                        require(all(e[k]==c[k] for k in ("case","side","decision","pattern","plan")),"Changed plan")
                        info=e.pop("quality")
                        filled=None
                        if c["state"]=="rejected":
                            require(info is None and c==e,"Risk bypass")
                        else:
                            require(c["state"] in ("closed","unfilled") and info,"Missing control outcome")
                            f={k:info[k] for k in ("bucket","ticks","age_ms","spread","bid","ask")}
                            require((f["bucket"],f["ticks"],f["age_ms"],f["spread"])==
                                    tuple(by_time[c["decision"]][1:5]) and
                                    canonical(model.predict(f,dict(c,branch=c["side"])))==canonical(info),
                                    "Unreproducible execution forecast")
                            if info["veto"]:
                                require(e["state"]=="rejected" and e["reason"]=="LOW_QUOTE_CONTINUITY",
                                        "Ignored quality veto")
                            if any(a["state"]=="order" for a in c["execution"]):
                                filled=int(c["state"]=="closed")
                                new.append((info["coords"],filled))
                        resolved=c["execution"][-1]["at"]
                        require(c["decision"]<=resolved<stamp(day+timedelta(days=1)),"Late or invalid outcome")
                        decisions.append((run,c["case"],s,d,c["decision"],c["pattern"],c["side"],
                                          canonical(info),canonical(c),canonical(e),filled,resolved))
                if d!=rules["reference"]:
                    model.attempts.extend(new)
                    for o in obs:
                        model.observe(o[1],o[-1])
            day+=timedelta(days=1)
    require(all(next(it,None) is None for it in (windows,controls,ledger)),"Extra sessions")
    return run,receipt,rows,decisions


def insert(conn,study):
    run,receipt,rows,decisions=study
    existing=conn.execute("SELECT receipt FROM midnight_quality_runs WHERE run_id=?",(run,)).fetchone()
    if existing:
        require(existing[0]==canonical(receipt),"Conflicting study")
        for table,batch in (("midnight_quality_windows",rows),("midnight_quality_decisions",decisions)):
            stored=conn.execute("SELECT * FROM "+table+" WHERE run_id=? ORDER BY symbol,day,decision",(run,))
            require(all(tuple(a)==b for a,b in zip(stored,batch,strict=True)),"Imported records differ")
        return 0,0
    conn.execute("INSERT INTO midnight_quality_runs VALUES (?,?,?)",(run,canonical(receipt),db.utc_now()))
    conn.executemany("INSERT INTO midnight_quality_windows VALUES (?,?,?,?,?,?,?,?,?)",rows)
    conn.executemany("INSERT INTO midnight_quality_decisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",decisions)
    return len(rows),len(decisions)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("prior",type=Path)
    args=parser.parse_args()
    studies=[verified(args.root,b,args.prior) for b in FEEDS]
    db.initialize()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        counts=[insert(conn,study) for study in studies]
    print(counts)
