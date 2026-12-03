"""Credit actual TestClient requests to registered routes during passing contract tests."""
import csv
import json
from pathlib import Path
import re
import sys

import pytest
from starlette.testclient import TestClient

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
out=Path(__file__).resolve().parent
ledger=list(csv.DictReader((root/"tradeforge-audit-evidence/backend/operations.csv").open(encoding="utf-8-sig")))
routes=sorted([(r["Method"],r["Entry path"],re.compile("^"+re.sub(r"\{[^}]+\}","[^/]+",r["Entry path"])+"$"),r["Operation ID"]) for r in ledger],key=lambda r:r[1].count("{"))
active=None
seen={}
passed=set()
send=TestClient.send

def capture(client,request,*args,**kwargs):
    result=send(client,request,*args,**kwargs)
    if active:
        path=request.url.path
        title=getattr(client.app,"title","")
        if title=="TradeForge Local API" and path.startswith("/api/"):
            path="/research"+path
        if title in ("TradeForge","TradeForge Local API"):
            for method,pattern,regex,operation in routes:
                if method==request.method and regex.fullmatch(path):
                    seen.setdefault((operation,pattern,active),set()).add(result.status_code)
                    break
    return result

class Recorder:
    def pytest_runtest_logstart(self,nodeid,location):
        global active
        active=nodeid
    def pytest_runtest_logreport(self,report):
        if report.when=="call" and report.passed:
            passed.add(report.nodeid)
    def pytest_runtest_logfinish(self,nodeid,location):
        global active
        active=None
    def pytest_sessionfinish(self,session,exitstatus):
        rows=[dict(id=i,route=route,node=node,status=sorted(s)) for (i,route,node),s in sorted(seen.items()) if node in passed]
        (out/"test-route-hits.json").write_text(json.dumps(rows,indent=2))
        print("Recorded routes",len({row["id"] for row in rows}),"passing nodes",len(passed),flush=True)

if __name__=="__main__":
    TestClient.send=capture
    wanted=("test_workflows.py","test_market_contracts.py","test_ai_review_decisions.py","test_ai_evidence_snapshot.py",
            "test_workspace_tools.py","test_smt_monitor.py","test_fixed_point_api.py","test_archive_replay.py",
            "test_plan_paper.py","test_arrival_capture.py","test_market_depth.py","test_recorded_market_entry.py",
            "test_recorded_limit_entry.py","test_recorded_session.py","test_strategy_definition.py","test_strategy_routes.py",
            "test_strategy_evaluator.py","test_saved_scans.py","test_live_market.py","test_drawings.py",
            "test_journal_filters.py","test_recorded_backtest.py","test_tick_replay.py","test_indicators.py")
    files=[str(p.relative_to(root)) for parent in ("research_backend/tests","tests") for p in sorted((root/parent).glob("test_*.py"))
           if p.name in wanted or any(s in p.stem for s in ("journal","decision_review","strategy_builder","signal_snapshot","workspace","smt_monitor","data_library","drawing","import","backtest","strategy_routes"))]
    print("pytest -q -ra -p no:cacheprovider",*files,flush=True)
    sys.exit(pytest.main(["-q","-ra","-p","no:cacheprovider",*files],plugins=[Recorder()]))
