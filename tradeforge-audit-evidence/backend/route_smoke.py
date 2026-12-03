"""Exercise empty, expected rejection and positive lifecycle routes in a disposable store."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient


def run(storage):
    os.environ["TRADEFORGE_STORAGE"] = storage
    os.environ["TRADEFORGE_DATA_DIR"] = str(Path(storage, "research"))
    from tradeforge.api import app
    from research_backend.app import main
    from research_backend.app.strategy_routes import template_v2

    result = []
    base = "/research/api"
    missing_hash = "0" * 64

    def check(method, path, status, label, verify=None, **kwargs):
        reply = client.request(method, path, **kwargs)
        content = reply.json() if "application/json" in reply.headers.get("content-type","") else reply.text
        passed = reply.status_code == status and (verify(content) if verify is not None else True)
        result.append(dict(method=method,path=path,status=reply.status_code,expected=status,label=label,
                           contract_verified=bool(passed),assertion="status and response field" if verify else "status",
                           body=content if reply.status_code >= 400 else None))
        return content

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        with (patch("tradeforge.market.MT5Connection.connected", return_value=False),
              patch.object(main, "mt5_connection", return_value={"connected":False}),
              patch.object(main, "mt5_rates", side_effect=RuntimeError("Audit: terminal unavailable")),
              patch.object(main, "mt5_recent_deals", side_effect=RuntimeError("Audit: terminal unavailable"))):
            check("GET","/api/mt5",200,"MT5 status with disconnected broker double",
                  lambda b:b == {"status":"DISCONNECTED"})
            check("GET",base+"/overview",200,"Overview on empty store",
                  lambda b:b["journal_count"] == 0 and not b["recent_trades"])
            check("GET",base+"/market/status",200,"Provider status with disconnected broker double",
                  lambda b:b["demo"] and not b["mt5"]["connected"])
            check("POST",base+"/market/import/mt5",503,"Broker candle import unavailable",
                  lambda b:"terminal unavailable" in b["detail"],json={})
            check("POST",base+"/market/import/mt5-deals",503,"Broker deals import unavailable",
                  lambda b:"terminal unavailable" in b["detail"])
        check("POST","/api/datasets/mt5",422,"MT5 catalog rejects unsupported D1 before broker access",
              lambda b:"M1 through M30" in b["detail"],json=dict(symbol="EURUSD",timeframe="D1",start=0,end=86400))
        check("GET",base+"/market/mt5/stream",422,"MT5 stream rejects invalid timeframe before broker access",
              params=dict(timeframe="unsupported"))
        for tail in ("/trades","/ai/packages","/ai/reviews","/datasets","/market/imported-deals","/backtest/runs",
                     "/historical-strategy-runs/v1/partitions","/historical-strategy-runs/v1",
                     "/strategy-evaluations/v1/runs","/indicators/smt/history","/indicators/smt/alerts"):
            params=dict(strategy_version_id="missing") if tail.endswith(("/historical-strategy-runs/v1","/runs")) else {}
            if tail.endswith("/partitions"):
                params=dict(feed_id="missing",symbol="EURUSD")
            check("GET",base+tail,200,"Empty collection",params=params)
        check("GET",base+"/chart-snapshots/"+missing_hash,422,"Unknown frozen snapshot",
              lambda b:b["detail"]=="Linked chart snapshot unavailable")
        check("GET",base+"/chart-snapshots",200,"Unknown event has no saved snapshots",
              lambda b:b==[],params={"event_key":missing_hash,"status":"SMT_CONFIRMED"})
        check("GET",base+"/datasets/"+missing_hash,404,"Unknown research dataset",
              lambda b:isinstance(b.get("detail"),str) and b["detail"]!="Not Found")
        for suffix in ("","/candles"):
            check("GET",base+"/indicators/signals/"+missing_hash+suffix,404,"Unknown confirmed signal",
                  lambda b:b["detail"].startswith("Signal "),params={"status":"SMT_CONFIRMED"})
        check("GET",base+"/indicators/signals/"+missing_hash+"/plans",200,"Unknown signal has no linked plans",
              lambda b:b==[])

        prefix = base+"/historical-strategy-runs/v1/"
        check("GET",prefix+"selections",200,"Registered historical selections",
              lambda b:"approved" in b and b["recorded_readiness"]=="BLOCKED")
        for tail in ("","/checkpoint","/decisions","/attempts","/opportunities","/intents",
                     "/recorded-sessions","/decisions/1794528000",
                     "/decisions/1794528000/evidence/"+missing_hash+"/"+missing_hash,
                     "/decisions/1794528000/evidence/"+missing_hash+"/"+missing_hash+"/chart"):
            check("GET",prefix+missing_hash+tail,404,"Unknown historical run",
                  lambda b:isinstance(b.get("detail"),str) and b["detail"] != "Not Found")
        for tail in ("cancel","resume"):
            check("POST",prefix+missing_hash+"/"+tail,404,"Unknown historical run transition",
                  lambda b:isinstance(b.get("detail"),str) and b["detail"] != "Not Found")
        check("POST",base+"/forex/retry",422,"Misaligned retry hour rejected before acquisition",
              lambda b:"completed UTC hour" in b["detail"],params={"hour":1})
        check("POST",base+"/forex/bi5",422,"Wrong BI5 filename rejected",
              lambda b:"filename" in b["detail"],params={"hour":1763038800,"symbol":"EURUSD"},
              files={"file":("wrong.bi5",b"","application/octet-stream")})
        check("POST",base+"/market/import/reviewed",422,"Unrecognized reviewed archive rejected",
              lambda b:"checksum" in b["detail"],files={"file":("unknown",b"audit","application/octet-stream")})
        strategy = base+"/strategies/v1"
        check("GET",strategy+"/capabilities",200,"Versioned strategy capability contract")
        check("GET",strategy+"/templates",200,"Both strategy templates present",
              lambda b:{row["id"] for row in b}=={"bullish","bearish"})
        draft = template_v2("bearish")
        validation = check("POST",strategy+"/validate",200,"Draft template validates",json=draft)
        assert validation.get("valid"), validation
        record = check("POST",strategy,201,"Create draft",json=draft)
        url = strategy+"/"+record["strategy_id"]
        check("GET",strategy,200,"Draft returned in authoring list",
              lambda b:any(r["strategy_id"]==record["strategy_id"] for r in b))
        check("GET",url,200,"Draft reopens with same version ID",
              lambda b:b["version_id"]==record["version_id"])
        check("GET",url+"/history",200,"Draft has one immutable version",
              lambda b:[r["version_id"] for r in b]==[record["version_id"]])
        check("POST",url+"/duplicate",201,"Duplicate produces a new draft identity",
              lambda b:b["strategy_id"]!=record["strategy_id"] and b["status"]=="DRAFT",
              json={"expected_version":1})
        check("POST",url+"/revisions",201,"Append a named revision",
              lambda b:b["version"]==2,json={"expected_version":1,"definition":dict(draft,name="Audit revision")})
        check("GET",url+"/compare",200,"Compare returns exact changed name",
              lambda b:any(c["path"]=="name" and c["after"]=="Audit revision" for c in b["changes"]),
              params={"from_version":1,"to_version":2})
        arrival = base+"/market/arrival"
        check("GET",base+"/paper/plans/TD-000000000000/fills/missing",404,"Unknown paper fill",
              lambda b:b["detail"]=="Paper fill unavailable")
        check("POST",base+"/indicators/smt/monitor/archive",422,"Missing archive watch configuration",json={})
        check("POST",arrival+"/capture/start",422,"Invalid schema rejected before connecting to MT5",
              json={"symbols":[],"timeframes":[],"poll_seconds":0})
        check("POST",arrival+"/capture/stop",200,"Stop idle arrival capture safely",
              lambda b:isinstance(b,dict))
        check("POST",arrival+"/manifests",409,"Completed window without a capture session cannot be sealed",
              lambda b:b["detail"]=="No recorded capture session for this scope",
              json={"symbol":"EURUSD","feed_id":"capture-"+"0"*40,"timeframe":"M1",
                    "price_basis":"BID","start":1763038800,"end":1763038860})
        check("POST",arrival+"/manifests/"+missing_hash+"/aggregate-m5",404,"Missing frozen manifest cannot aggregate",
              lambda b:b["detail"]=="Frozen arrival manifest unavailable")
        check("GET",base+"/learning/reviews",200,"No records to review in empty store",lambda b:b==[])
        report = check("GET",base+"/month-replay/2025-11",200,"Inspect month without registered archives")
        if report.get("session"):
            check("GET",base+"/month-replay/2025-11/"+report["session"]+"/steps",200,
                  "No monthly steps committed",lambda b:b==[])
        check("GET",base+"/month-replay/2025-11/"+missing_hash+"/steps",404,"Unknown monthly replay session",
              lambda b:b["detail"]=="Unknown monthly session")
        check("POST",base+"/strategy-evaluations/v1/validate",422,"Incomplete evaluator envelope rejected",json={})
        check("GET",base+"/strategy-evaluations/v1/"+missing_hash+"/decisions/1794528000",404,
              "Unknown evaluator decision",
              lambda b:isinstance(b["detail"],str) and b["detail"]!="Not Found")

    return result


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tradeforge-api-checks-") as storage:
        cases = run(storage)
    print(json.dumps(cases,indent=2))



