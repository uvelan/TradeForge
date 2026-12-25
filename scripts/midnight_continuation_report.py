"""Separate retrospective and forward comparisons with paired diagnostics."""
import argparse
from datetime import date, datetime, UTC
import json
from pathlib import Path
from statistics import fmean
import time

from research_backend.app.midnight_market import stamp
from scripts.midnight_continuation import digest,fingerprint,prospective
from scripts.midnight_learning import FEEDS,require
from scripts.midnight_prospective import next_day
from scripts.midnight_walk_report import metrics,save


def summarize(root):
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==fingerprint(),"Registration mismatch")
    summary,changes,status,forecasts=[],[],[],[]
    scores={"liquidity":[],"continuation":[]}
    for broker in FEEDS:
        folder=root/broker
        receipt=json.loads((folder/"receipt.json").read_bytes())
        run=doc["feeds"][broker]["run"]
        require(receipt==dict(run=run,registration=digest(root/"registration.json"),
                              ledger=digest(folder/"historical.jsonl"),observations=digest(folder/"observations.jsonl")),
                "Study receipt mismatch")
        history=[json.loads(line) for line in (folder/"historical.jsonl").read_bytes().splitlines()]
        labels={r["case"]:r for r in map(json.loads,(folder/"observations.jsonl").read_bytes().splitlines())}
        future=[]
        directory=root/"prospective"/broker
        day,_=next_day(directory,doc)
        for path in sorted(directory.glob("*.json")):
            r=json.loads(path.read_bytes())
            require(path.stem==r["day"] and doc["first_session"]<=r["day"]<str(day)
                    and r["broker"]==broker and [s["symbol"] for s in r["sessions"]]==doc["pairs"]
                    and all(s["day"]==r["day"] for s in r["sessions"]),"Invalid forward ledger")
            future.extend(r["sessions"])
        status.append(dict(broker=broker,price_observations=len(labels),
                           touches=sum(r["touch"] for r in labels.values()),
                           continuations=sum(r["continuation"] is True for r in labels.values()),
                           first=doc["first_session"],scored_sessions=len(future)//2,next_session=str(day)))
        for scope,sessions in (("historical",history),("prospective",future)):
            if not sessions:
                continue
            for symbol in doc["pairs"]:
                subset=[s for s in sessions if s["symbol"]==symbol]
                for policy in ("execution","continuation"):
                    cases=[c for s in subset for c in s[policy]]
                    stats=metrics(cases)
                    summary.append(dict(scope=scope,broker=broker,pair=symbol,policy=policy,sessions=len(subset),
                                        complete=sum(s["complete"] for s in subset),**stats,
                                        win_pct=round(100*stats["wins"]/stats["closed"],3) if stats["closed"] else None))
                for s in subset:
                    original={c["case"]:c for c in s["execution"]}
                    for c in s["continuation"]:
                        b=original.get(c["case"])
                        if not c.get("forecast") and c["state"]=="rejected":
                            continue
                        f=c.get("forecast") or {}
                        link=(f"/?midnight={symbol}/{s['day']}/adaptive&policy=continuation"
                              f"&case={c['case']}&at={c['decision']}&run={run}") if scope=="historical" else ""
                        info=dict(scope=scope,broker=broker,pair=symbol,day=s["day"],case=c["case"],
                                  side=c["side"],control=b["state"] if b else "new",old_r=b["net_r"] if b else None,
                                  result=c["state"],net_r=c["net_r"],reason=c["reason"],score=f.get("entry_score"),
                                  replay=link)
                        if b is None or b["state"]!=c["state"] or b["net_r"]!=c["net_r"]:
                            changes.append(info.copy())
                        label=labels.get(c["case"]) if scope=="historical" else None
                        for key in scores:
                            estimate=f.get(key,{})
                            prob=estimate.get("probability")
                            y=label["touch" if key=="liquidity" else key] if label else None
                            info[key]=prob
                            info[key+"_actual"]=y
                            if prob is not None and y is not None:
                                scores[key].append(((prob-int(y))**2,(estimate["background"]-int(y))**2))
                        forecasts.append(info)
    save(root/"summary.csv",summary)
    save(root/"status.csv",status)
    if changes:
        save(root/"changes.csv",changes)
    if forecasts:
        save(root/"forecasts.csv",forecasts)
    accuracy=[]
    for key,values in scores.items():
        if values:
            model,prior=map(fmean,zip(*values))
            accuracy.append(dict(label=key,n=len(values),brier=model,background_brier=prior))
    if accuracy:
        save(root/"accuracy.csv",accuracy)
    print(status,accuracy,flush=True)


def collect(root,previous,wait):
    doc=json.loads((root/"registration.json").read_bytes())
    day=date.fromisoformat(doc["first_session"])
    due=stamp(day,5)+300
    if wait:
        require(0<due-time.time()<86400,"Outside one-shot window")
        print("Waiting for the registered capture at",datetime.fromtimestamp(due,UTC).isoformat(),flush=True)
        while time.time()<due:
            time.sleep(max(0,min(60,due-time.time())))
    pending=set(FEEDS)
    results={}
    while pending:
        for broker in sorted(pending.copy()):
            if next_day(root/"prospective"/broker,doc)[0]!=day:
                results[broker]="already scored"
                pending.remove(broker)
                continue
            if not (previous/"prospective"/broker/(str(day)+".json")).exists():
                results[broker]="pending source"
                continue
            try:
                results[broker]=prospective(root,broker,previous)
                if results[broker]=="scored":
                    pending.remove(broker)
            except (OSError,ValueError,KeyError) as exc:
                results[broker]=str(exc)
        (root/"collection.json").write_text(json.dumps(results,indent=2))
        if not wait or time.time()>=due+1800 or not pending:
            break
        time.sleep(30)
    print(results,flush=True)
    summarize(root)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--capture-root",type=Path)
    parser.add_argument("--wait",action="store_true")
    a=parser.parse_args()
    if a.capture_root:
        collect(a.root,a.capture_root,a.wait)
    else:
        summarize(a.root)
