"""Exercise original or repaired operator REST/journal paths against pinned real ticks."""
import argparse
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import httpx

SESSION = "GBPUSD/2026-06-03/baseline"
CASES = [("4697798064b568e4d124",1780472340), ("03af6cf2ba0ebe52881d",1780476120)]
SECOND = [134450,134540,134435]
END = 1780477260


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


@contextmanager
def server(repo, data, storage, port=None, *, logs=None):
    logs = logs or storage
    port = port or free_port()
    env=dict(os.environ,TRADEFORGE_STORAGE=str(storage),TRADEFORGE_DATA_DIR=str(storage/"research"),
             TRADEFORGE_MIDNIGHT_QUOTES=str(data))
    (logs / "api-port.txt").write_text(str(port))
    with (logs/"api.log").open("a") as log:
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port",str(port)],
                              cwd=repo,env=env,stdout=log,stderr=log)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}",timeout=30,trust_env=False) as cli:
                for _ in range(300):
                    if proc.poll() is not None:
                        raise RuntimeError((logs/"api.log").read_text()[-2000:])
                    try:
                        if cli.get("/api/health").is_success:
                            break
                    except (httpx.ConnectError, httpx.ReadError) as exc:
                        with (logs / "api-startup.log").open("a") as trace:
                            print(type(exc).__name__, str(exc), file=trace)
                    time.sleep(.1)
                else:
                    raise RuntimeError("API startup timed out")
                yield cli
        finally:
            # Kill the Windows venv launcher and its child server together.
            if os.name=="nt":
                subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True)
            else:
                proc.terminate()
            (logs / "api-exit.txt").write_text(str(proc.wait(timeout=20)))


def count(storage):
    with closing(sqlite3.connect((storage/"research"/"tradeforge.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        return {t:db.execute(f"select count(*) from {t}").fetchone()[0]
                for t in ("midnight_operator_decisions","journal_entries","plan_paper_events")}


def fetch(cli, at):
    cases=cli.get("/research/api/midnight/"+SESSION,params={"at":at}).raise_for_status().json()["cases"]
    out={}
    for c in cases:
        if c["id"] in {x[0] for x in CASES}:
            out[c["id"]]=dict(mechanical=c["events"],operator=c.get("operator"),events=c.get("operator_events",[]))
    return out


def batch(repo, data, cli):
    """Rebuild the batch from immutable submitted plans, using checkout-local frozen execution."""
    sys.path.insert(0,str(repo))
    from research_backend.app.midnight_execution import simulate
    from research_backend.app.midnight_market import Market, stamp
    rules=json.loads((repo/"research_backend/app/midnight_rules.json").read_text())
    manifest=json.loads((repo/"docs/midnight-fvg/manifest.json").read_text())
    day=date(2026,6,3)
    quotes,minutes,_=Market(data,manifest,"GBPUSD").session(day)
    frame=cli.get("/research/api/midnight/"+SESSION,params={"at":END}).raise_for_status().json()
    cases=[]
    for case in frame["cases"]:
        saved=case.get("operator")
        if saved and saved["kind"]=="paper":
            cases.append(dict(id=case["id"],decision=saved["at"],plan=saved["plan"],branch=case["branch"],
                              decision_quote=case["decision_quote"],events=[dict(at=saved["at"],state="qualified")]))
    simulate(cases,quotes,minutes,stamp(day,5),END,rules,rules["variants"]["baseline"])
    return {case["id"]:case["events"][1:] for case in cases}


def run(repo,data,scenario,levels,mode):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        with server(repo,data,root) as cli:
            initial=count(root)
            def save(i):
                cid,at=CASES[i]
                kind="pass" if i==0 and scenario=="pass" else "paper"
                response=cli.post("/research/api/midnight/"+SESSION,json={"case":cid,"at":at,"kind":kind,
                      "levels":None if kind=="pass" else (levels if i==0 else SECOND)})
                return response.raise_for_status().json()
            # Save the later choice first to prove that insertion order does not own the slot.
            only_later=None
            if scenario!="simultaneous":
                save(1)
                only_later=fetch(cli,END)
                assert only_later[CASES[1][0]]["events"][-1]["reason"]=="TARGET"
            if scenario=="simultaneous":
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results=list(pool.map(save,[0,1,0,1]))
                assert results[0]==results[2] and results[1]==results[3]
            else:
                for i in (0,1): assert save(i)==save(i)
            after=count(root)
            assert after==dict(midnight_operator_decisions=2,journal_entries=2,plan_paper_events=0)
            history=cli.get("/research/api/journal/page",params={"limit":10}).raise_for_status().json()["items"]
            assert {x["content"] for x in history}=={c["operator"]["replay"] for c in fetch(cli,END).values()}
            before_second=fetch(cli,CASES[1][1]-1)
            assert all(c.get("operator") is None or c["operator"]["at"]<CASES[1][1] for c in before_second.values())
            activation=fetch(cli,CASES[1][1]+1)
            resolution=fetch(cli,END)
            shared=batch(repo,data,cli)
            if mode=='after':
                assert all(resolution[key]['events']==events for key,events in shared.items())
            else:
                assert shared[CASES[1][0]][-1]['reason']=='PAIR_BUSY'
            assert count(root)==after
        with server(repo,data,root) as cli:
            assert fetch(cli,END)==resolution
            assert fetch(cli,CASES[1][1]-1)==before_second
            assert fetch(cli,END)==resolution
            assert count(root)==after
        # Both routes use the same causal pair occupancy only after the repair.
        if scenario in ("resting","open","simultaneous","lower-resting"):
            assert resolution[CASES[1][0]]["events"][-1]["reason"]==("PAIR_BUSY" if mode=="after" else "TARGET")
        else:
            assert resolution[CASES[1][0]]["events"][-1]["reason"]=="TARGET"
        if scenario in ("resting","open","free","pass","lower-resting"):
            earlier=activation[CASES[0][0]]["events"]
            assert ([e["state"] for e in earlier] or ["pass"])[-1]=={
                "lower-resting":"order","resting":"order","open":"filled","free":"closed","pass":"pass"}[scenario]
        if scenario=="lower-resting": assert not any(e["state"]=="filled" for e in resolution[CASES[0][0]]["events"])
        if scenario=="resting": assert resolution[CASES[0][0]]["events"][-1]["reason"]=="TARGET"
        return dict(scenario=scenario,first_levels=levels,later_levels=SECOND,case_ids=CASES,
                    first_saved="concurrent first submissions" if scenario=="simultaneous" else "later decision",
                    shared_batch=shared,writes_before=initial,writes_after_submissions=after,
                    writes_after_reads_and_restart=count(root),journal=[dict(id=r["id"],locator=r["content"]) for r in history],
                    only_later=only_later,at_later_activation=activation,resolution=resolution,
                    restart_advance_reproduced=True,future_saved_decision_hidden=True)


def other_pair(repo,data):
    """Keep a genuine AUDUSD order resting while a GBPUSD operator instruction executes."""
    pair="AUDUSD/2026-06-03/baseline"
    earlier="8d8cea1b4e2e31f900a5"
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        with server(repo,data,root) as cli:
            for path,payload in [
                (pair,dict(case=earlier,at=1780470900,kind="paper",levels=[60000,59900,60100])),
                (SESSION,dict(case=CASES[1][0],at=CASES[1][1],kind="paper",levels=SECOND))]:
                cli.post("/research/api/midnight/"+path,json=payload).raise_for_status()
            frame=cli.get("/research/api/midnight/"+pair,params={"at":CASES[1][1]+1}).raise_for_status().json()
            aud=next(c for c in frame["cases"] if c["id"]==earlier)
            assert [e["state"] for e in aud["operator_events"]]==["order"]
            gbp=fetch(cli,END)[CASES[1][0]]
            assert gbp["events"][-1]["reason"]=="TARGET"
            writes=count(root)
            assert writes==dict(midnight_operator_decisions=2,journal_entries=2,plan_paper_events=0)
            return dict(scenario="other-pair",foreign_session=pair,foreign_id=earlier,
                        foreign_operator=aud["operator"],foreign_events_at_gbp_activation=aud["operator_events"],
                        gbp_at_resolution=gbp,writes_after=writes)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("repo","data","out"):
        p.add_argument("--"+name,required=True,type=Path)
    p.add_argument("--mode",choices=("before","after"),required=True)
    args=p.parse_args()
    specs=[("resting",[134408,134350,134442])]
    if args.mode=="after":
        specs += [("open",[134414,134350,134540]),("free",[134540,134450,134580]),("pass",None),
                  ("simultaneous",[134408,134350,134442]),("lower-resting",[134403,134350,134442])]
    results=[run(args.repo.resolve(),args.data.resolve(),s,l,args.mode) for s,l in specs]
    if args.mode=="after": results.append(other_pair(args.repo.resolve(),args.data.resolve()))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(results,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print("Verified",len(results),"real quote HTTP scenarios")
