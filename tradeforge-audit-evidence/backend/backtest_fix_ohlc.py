import csv
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


def verify(root):
    # Import the application after assigning both roots, as start-api.ps1 does.
    os.environ["TRADEFORGE_STORAGE"] = root
    os.environ["TRADEFORGE_DATA_DIR"] = str(Path(root, "research"))
    from tradeforge.api import app
    from research_backend.app.main import app as research
    from research_backend.app.backtest import breakout_backtest

    routes = []
    for prefix, application in (("", app), ("/research", research)):
        for path, methods in application.openapi()["paths"].items():
            for method, operation in methods.items():
                routes.append(dict(method=method.upper(), path=prefix+path, function=operation["operationId"],
                                   summary=operation.get("summary", "")))

    source = Path("storage/tf-i08e-source/EURUSD_2026-11-16_M1_BID.csv")
    raw = source.read_bytes()
    bids = [
        dict(time=int(datetime.fromisoformat(r["Etc/UTC"]).timestamp()),
             **{k.lower(): Decimal(r[k]) for k in ("Open", "High", "Low", "Close")})
        for r in csv.DictReader(StringIO(raw.decode("utf-8-sig")))
    ]
    source_name = "EUR-USD_1Minute_BID_2026-11-16_00_00-23_59_Etc_UTC.csv"
    from research_backend.app.forex_coverage import router
    import_path = "/research" + router.prefix + "/candles"
    checks = []

    def check(label, method, path, status, **kwargs):
        response = client.request(method, path, **kwargs)
        checks.append(dict(label=label, method=method, route=path, expected=status,
                           actual=response.status_code, pass_=response.status_code == status,
                           body=response.text[:250] if response.status_code >= 400 else None))
        return response

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        check("mounted startup", "GET", "/api/health", 200)
        check("mounted research startup", "GET", "/research/api/health", 200)
        check("empty catalog", "GET", "/api/datasets", 200)
        check("missing dataset", "GET", "/api/datasets/missing", 404)
        dataset = check("catalog publication", "POST", "/api/datasets/simulation", 200,
                        json={"timeframe":"M5","start":1763942400,"end":1763946000}).json()["id"]
        check("catalog duplicate publication", "POST", "/api/datasets/simulation", 200,
              json={"timeframe":"M5","start":1763942400,"end":1763946000})
        check("published candle cutoff", "GET", f"/api/datasets/{dataset}", 200, params={"cutoff":1763943000})
        check("missing research candle history", "GET", "/research/api/market/candles", 404,
              params={"source":"DUKASCOPY_SAVED"})
        check("blank broker depth symbol", "GET", "/research/api/market/mt5/depth", 422,
              params={"symbol":" "})
        check("missing cursor", "GET", "/research/api/journal/trade-decisions", 404, params={"before":"missing"})
        check("journal page bound", "GET", "/research/api/journal/trade-decisions", 422, params={"limit":201})
        check("idle capture", "GET", "/research/api/market/arrival/capture", 200)
        check("empty frozen manifests", "GET", "/research/api/market/arrival/manifests", 200)
        check("indicator registry", "GET", "/research/api/indicators", 200)
        check("invalid backtest parameters", "GET", "/research/api/backtest", 422,
              params={"target_r":0})
        imported = check("reviewed provider CSV import", "POST", import_path, 200,
                         params={"symbol":"EURUSD","day":"2026-11-16"},
                         files={"file":(source_name,raw,"text/csv")}).json()
        check("repeat immutable CSV import", "POST", import_path, 200,
              params={"symbol":"EURUSD","day":"2026-11-16"},
              files={"file":(source_name,raw,"text/csv")})
        check("coverage receipt", "GET", "/research/api/datasets/"+imported["partitions"][0]["id"]+"/coverage", 200)
        finding = None
        for i in range(2, 500):
            sample = bids[i-2:i+23]
            if len(sample) != 25 or any(b["time"]-a["time"] != 60 for a,b in zip(sample,sample[1:])):
                continue
            prev, signal, entry_row = sample[1:4]
            if prev["high"] < signal["close"]:
                direction, stop = 1, min(prev["low"],signal["low"])
            elif prev["low"] > signal["close"]:
                direction, stop = -1, max(prev["high"],signal["high"])
            else:
                continue
            entry = entry_row["open"]
            risk = direction * (entry-stop)
            if risk <= 0:
                continue
            target = entry + direction * risk * 2
            first_twelve = sample[3:15]
            extra = sample[15]
            def touch(bar):
                return (bar["low"] <= stop, bar["high"] >= target) if direction == 1 else (
                         bar["high"] >= stop, bar["low"] <= target)
            if any(any(touch(bar)) for bar in first_twelve) or sum(touch(extra)) != 1:
                continue
            params = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED",
                          start=sample[0]["time"], end=sample[-1]["time"]+60)
            out = check("genuine OHLC backtest", "GET", "/research/api/backtest", 200, params=params).json()
            saved = check("save OHLC replay", "POST", "/research/api/backtest/runs", 201, json=params).json()
            assert out["trades"][0]["exit_time"] == first_twelve[-1]["time"]
            assert out["trades"][0]["result_r"] == -0.72
            assert saved["engine_version"] == 2
            run = saved["id"]
            loaded = check("reopen OHLC replay", "GET", "/research/api/backtest/runs/"+run, 200).json()
            check("OHLC has no quote evidence", "GET", f"/research/api/backtest/runs/{run}/trades/0/quotes", 409)
            finding = dict(params=params, run=run, outcome=out["trades"][0], snapshot_result_matches=loaded["result"]==out,
                           expected_exit_bar=first_twelve[-1], unexpected_extra_bar=extra, target=target,
                           expected_twelve_bar_result=(first_twelve[-1]["close"]-entry)*direction/risk,
                           source_rows=sample[:16])
            break
        skipped_open = None
        for i in range(0, 500):
            sample = bids[i:i+25]
            if len(sample) != 25 or any(b["time"]-a["time"] != 60 for a,b in zip(sample,sample[1:])):
                continue
            prev, signal, entry_row = sample[:3]
            if prev["high"] < signal["close"]:
                direction, stop = 1, min(prev["low"],signal["low"])
            elif prev["low"] > signal["close"]:
                direction, stop = -1, max(prev["high"],signal["high"])
            else:
                continue
            entry = entry_row["open"]
            risk = direction * (entry-stop)
            if risk <= 0:
                continue
            target = entry + 2 * risk * direction
            for bar in sample[2:14]:
                s = bar["low"] <= stop if direction == 1 else bar["high"] >= stop
                t = bar["high"] >= target if direction == 1 else bar["low"] <= target
                if s or t:
                    break
            if not t or s:
                continue
            params = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED",
                          start=sample[0]["time"], end=sample[-1]["time"]+60)
            result = check("genuine opening-boundary backtest", "GET", "/research/api/backtest", 200,
                           params=params).json()
            assert result["trades"][0]["entry_time"] == entry_row["time"]
            assert result["trades"][0]["exit_time"] == bar["time"]
            assert result["trades"][0]["result_r"] == 2
            skipped_open = dict(params=params, expected=dict(entry=entry, stop=stop, target=target, result_r=2,
                                signal=signal, previous=prev, entry_bar=entry_row, exact_exit_bar=bar),
                                observed_trades=result["trades"])
            break
        assert skipped_open, "No real-data case tests first eligible setup"

        assert finding, "No real-data case distinguishes the windows"
        assert all(c["pass_"] for c in checks), checks
    registry = research.openapi()["paths"]
    return dict(routes=routes, checks=checks, real_case=finding, opening_boundary=skipped_open, source=dict(path=source.as_posix(),
                rows=len(bids),sha256=sha256(raw).hexdigest(), receipt=imported["source"]),
                route_counts=dict(catalog=sum(not r["path"].startswith("/research/") for r in routes),
                                  research=sum(len(methods) for methods in registry.values())))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tradeforge-backend-audit-") as root:
        print(json.dumps(verify(root), indent=2, default=str))



