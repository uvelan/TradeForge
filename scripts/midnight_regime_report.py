"""Continuous incremental ingestion of verified sessions and separate performance reports."""
import argparse
from collections import defaultdict
from datetime import date, datetime, UTC
import json
from pathlib import Path
import time

from research_backend.app.midnight_market import stamp
from research_backend.app.midnight_regime_api import summary,stats
from scripts.midnight_learning import FEEDS,require
from scripts.midnight_prospective import next_day
from scripts.midnight_regime import read_study,advance,signature
from scripts.midnight_walk_report import save


def report(root):
    totals,by_setup,decisions,status=[],[],[],[]
    combined=defaultdict(list)
    for broker in FEEDS:
        historical,future,upcoming,_=read_study(root,broker)
        status.append(dict(broker=broker,scored_sessions=len(future)//2,next_session=str(upcoming)))
        for scope,rows in (("historical",historical),("prospective",future)):
            if not rows:
                continue
            for pair in ("AUDUSD","GBPUSD"):
                result=summary(rows,pair,scope)
                population=dict(scope=scope,broker=broker,pair=pair)
                for name in ("control","regime"):
                    totals.append(dict(**population,policy=name,sessions=result["sessions"],
                                       complete=result["complete"],**result[name]))
                for group in result["patterns"]:
                    by_setup.append(dict(**population,**group))
            for session in rows:
                for c in session["cases"]:
                    env=c["environment"]
                    combined[scope,env["name"]].append(c)
                    if not c["control"]["placed"]:
                        continue
                    link=(f"/?midnight={session['symbol']}/{session['day']}/adaptive&policy=regime"
                          f"&case={c['case']}&at={c['decision']}&run={session['run']}") if scope=="historical" else ""
                    decisions.append(dict(scope=scope,broker=broker,pair=session["symbol"],day=session["day"],
                        decision=c["decision"],side=c["side"],pattern=c["pattern"],regime=env["name"],
                        volatility=env["volatility"],activity=env["activity"],efficiency=env["efficiency"],
                        prior_days=env["prior"]["days"],prior_r=env["prior"]["net_r"],action=env["action"],
                        control=c["control"]["state"],control_r=c["control"]["net_r"],
                        result=c["regime"]["state"],net_r=c["regime"]["net_r"],replay=link))
    grouped=[]
    for (scope,env),cases in sorted(combined.items()):
        for name in ("control","regime"):
            measures=stats(cases,name)
            # A drawdown across mixed feeds would imply a single portfolio.
            measures.pop("max_drawdown_r")
            keys={(r["pair"],r["decision"],r["side"]) for r in decisions if r["scope"]==scope
                  and r["regime"]==env and r["control" if name=="control" else "result"]=="closed"}
            grouped.append(dict(scope=scope,regime=env,policy=name,distinct_closed_keys=len(keys),**measures))
    for name,items in (("summary",totals),("setups",by_setup),("orders",decisions),
                       ("regimes",grouped),("status",status)):
        if items:
            save(root/(name+".csv"),items)
    print(status,flush=True)


def sync(root,source):
    """Drain contiguous completed days only. Do not skip a missing feed or duplicate a day."""
    doc=json.loads((root/"registration.json").read_bytes())
    require(doc["code"]==signature(),"Different registration")
    states={}
    for broker in FEEDS:
        try:
            while True:
                day,_=next_day(root/"prospective"/broker,doc)
                if time.time()<stamp(day,5)+60:
                    states[broker]=f"Waiting for close on {day}"
                    break
                if not (source/"prospective"/broker/f"{day}.json").exists():
                    states[broker]=f"Waiting for verified {day} quotes"
                    break
                status=advance(root,broker,source)
                if status!="scored":
                    states[broker]=status
                    break
                print(broker,day,"scored",flush=True)
        except (KeyError,ValueError,OSError) as exc:
            states[broker]=f"Verification failed: {exc}"
    (root/"collection.json").write_text(json.dumps(states,indent=2))
    return states


def watch(root,source,first_session=False):
    doc=json.loads((root/"registration.json").read_bytes())
    day=date.fromisoformat(doc["first_session"])
    due=stamp(day,5)+300
    if first_session:
        require(0<due-time.time()<86400,"Outside first session wait period")
        print("Waiting for",datetime.fromtimestamp(due,UTC).isoformat(),flush=True)
        while time.time()<due:
            time.sleep(max(0,min(60,due-time.time())))
    prior=None
    while True:
        state=sync(root,source)
        if prior!=state:
            report(root)
            prior=state
        if first_session and (time.time()>=due+1800 or all(
                next_day(root/"prospective"/b,doc)[0]>day for b in FEEDS)):
            return
        time.sleep(30 if first_session else 300)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--source",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--watch",action="store_true")
    mode.add_argument("--first-session",action="store_true")
    args=parser.parse_args()
    if args.watch or args.first_session:
        if not args.source:
            parser.error("Watching requires a verified source directory")
        watch(args.root,args.source,args.first_session)
    else:
        if args.source:
            print(sync(args.root,args.source))
        report(args.root)
