"""Exercise the production FastAPI GET via an isolated local application and database."""
import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import sys
import tempfile


def main():
    p=argparse.ArgumentParser()
    for k in ("repo","data","run","selected","out"):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    sys.path.insert(0,str(a.repo.resolve()))
    os.environ["TRADEFORGE_MIDNIGHT_QUOTES"]=str(a.data.resolve())
    with tempfile.TemporaryDirectory() as storage:
        os.environ["TRADEFORGE_STORAGE"]=storage
        os.environ["TRADEFORGE_DATA_DIR"]=str(Path(storage)/"research")
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from research_backend.app.db import initialize,transaction
        from research_backend.app.midnight_routes import router
        from research_backend.app.midnight_market import stamp
        app=FastAPI()
        app.include_router(router)
        initialize()
        selected=json.loads(a.selected.read_text())
        ids={r["id"] for r in selected}
        cs=[json.loads(s) for s in (a.run/"candidates.jsonl").read_text().splitlines()]
        requests=set()
        for c in cs:
            if c["id"] in ids:
                for t in (c["arm"],c.get("decision",c["arm"]),c["events"][-1]["at"]):
                    for dt in (-1,0,1):
                        for v in ("strict","baseline"):
                            requests.add((c["symbol"],c["day"],v,t+dt))
        for s in ("GBPUSD","AUDUSD"):
            for v in ("strict","baseline"):
                requests.add((s,"2026-09-07",v,stamp(date(2026,9,7),5)))
        problems=[]
        total=Counter()
        with TestClient(app) as client:
            for symbol,d,variant,at in sorted(requests):
                expected=sorted((c["id"],e.get("ms",e["at"]*1000),e["state"]) for c in cs if
                                (c["symbol"],c["day"],c["variant"])==(symbol,d,variant) for e in c["events"]
                                if e.get("ms",e["at"]*1000)<=at*1000)
                for mins in (3,15):
                    resp=client.get(f"/api/midnight/{symbol}/{d}/{variant}",params={"at":at,"frame_minutes":mins})
                    resp.raise_for_status()
                    body=resp.json()
                    total[str(mins)+"m_HTTP_GET"]+=1
                    observed=sorted((c["id"],e.get("ms",e["at"]*1000),e["state"]) for c in body["cases"] for e in c["events"])
                    if observed!=expected or any(b["available_at"]>at for b in body["candles"]):
                        problems.append([symbol,d,variant,at,mins])
        with transaction() as db:
            total["paper_or_pass_decisions"]=db.execute("SELECT count(*) FROM midnight_operator_decisions").fetchone()[0]
        result=dict(counts=total,discrepancies=problems)
        print(result)
        a.out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8",newline="\n")


if __name__=="__main__":
    main()
