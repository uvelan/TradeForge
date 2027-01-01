"""Closed fixture replay. No listeners, startup events, providers, live stores or worker tasks."""

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

from scripts.verify_independence import isolated_cli

GOLDEN = Path(__file__).resolve().parents[1] / "docs/legacy-fixtures.json"


def fingerprint(response):
    return {
        "status": response.status_code,
        "type": response.headers.get("content-type"),
        "attachment": response.headers.get("content-disposition"),
        "cache": response.headers.get("cache-control"),
        "bytes": len(response.content),
        "sha256": hashlib.sha256(response.content).hexdigest(),
    }


async def replay(operations):
    from research_backend.app import db, domain, job_ownership, main, ops_policy
    from research_backend.app.replay import reports
    from tradeforge import api

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if any(not path.resolve().is_relative_to(root) for path in (db.DATABASE, domain.EXPORT_DIR, domain.JOURNAL_FILE)):
        raise RuntimeError("Fixture paths escaped isolated storage")
    if db.DATABASE.exists():
        raise RuntimeError("Requires a clean fixture directory")

    stamp = "2026-01-02T03:50:00.000Z"
    archive = domain.EXPORT_DIR / "PKG-TEST.zip"
    with zipfile.ZipFile(archive, "x") as output:
        entry = zipfile.ZipInfo("fixture.json")
        entry.create_system = 0
        output.writestr(entry, b"{}")
    data = archive.read_bytes()
    domain.JOURNAL_FILE.write_bytes(b"# Fixture\n")
    with closing(sqlite3.connect(db.DATABASE)) as conn:
        conn.row_factory = sqlite3.Row
        db.initialize_sqlite(conn)
        conn.execute(
            "INSERT INTO ai_packages(id,knowledge_cutoff,location,sha256,created_at) VALUES(?,?,?,?,?)",
            ("PKG-TEST", stamp, archive.name, hashlib.sha256(data).hexdigest(), stamp),
        )
        conn.commit()
    broker = Mock(spec_set=["connected", "historical_candles"])
    broker.connected.return_value = False
    broker.historical_candles.return_value = ("test", 100000, [])
    application = api.create_app(broker=broker)
    catalog = Mock(spec_set=["list", "read", "ingest", "publish", "validate_range"])
    catalog.list.return_value = []
    catalog.read.return_value = {"id": "fixture", "candles": []}
    catalog.ingest.return_value = catalog.publish.return_value = "fixture"
    application.state.catalog = catalog
    receipts = {}
    covered = set()

    async def check(client, template, path=None, status=200, body=None, label="ok"):
        method = "GET" if body is None else "POST"
        surface = "/research" if template.startswith("/research/") else "root"
        key = f"{surface} {method} {template}"
        if key not in operations or f"{key} {label}" in receipts:
            raise AssertionError(key)
        response = await client.request(method, path or template, **({} if body is None else {"json": body}))
        if response.status_code != status:
            raise AssertionError((key, status, response.status_code))
        if status == 200:
            covered.add(key)
        receipts[f"{key} {label}"] = fingerprint(response)
        return response

    dispatches = 0

    async def tripwire(scope, receive, send):
        nonlocal dispatches
        dispatches += 1
        from starlette.responses import Response

        await Response(status_code=418)(scope, receive, send)

    blocked = api.create_app(broker=broker)
    blocked.router = tripwire
    transport = httpx.ASGITransport(app=blocked)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        if (await client.get("/api/health")).status_code != 418 or dispatches != 1:
            raise AssertionError("Router tripwire not armed")
        for key in operations:
            _, method, path = key.split()
            path = re.sub(r"\{[^}]+\}", "fixture", path)
            response = await client.request(method, path, headers={"Origin": "https://invalid.example"})
            if (
                dispatches != 1
                or response.status_code != 403
                or response.content != b'{"detail":"Untrusted origin"}'
                or response.headers.get("content-type") != "application/json"
            ):
                raise AssertionError(key)

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        await check(client, "/api/health")
        await check(client, "/api/datasets")
        await check(client, "/api/datasets/{dataset_id}", "/api/datasets/fixture")
        await check(client, "/api/mt5")
        await check(client, "/api/datasets/simulation", body={})
        await check(client, "/api/datasets/mt5", body={"symbol": "EURUSD", "timeframe": "M1", "start": 0, "end": 60})
        await check(client, "/api/datasets/mt5", body={}, status=422, label="invalid")
        broker.historical_candles.assert_called_once()
        await check(client, "/api/v31/report", status=503, label="absent")
        application.state.v31_report = reports.synthetic
        await check(client, "/api/v31/report")
        with (
            patch.object(main, "utc_now", return_value=stamp),
            patch.object(ops_policy, "identity", return_value="fixture"),
            patch.object(job_ownership, "now_ms", return_value=1767325800000),
        ):
            for part in (
                "health",
                "journal",
                "datasets",
                "ai/packages",
                "ai/reviews",
                "trades",
                "analytics",
                "backtest/runs",
                "journal/trade-decisions",
                "operations/jobs",
                "journal/download",
                "replay/last-checkpoint",
            ):
                await check(client, "/research/api/" + part)
        await check(
            client,
            "/research/api/replay/sessions",
            "/research/api/replay/sessions?symbol=EURUSD&timeframe=M1&source=DEMO",
        )
        await check(client, "/research/api/market/candles", "/research/api/market/candles?limit=10&source=DEMO")
        bars = [dict(time=i * 60, open=p, high=p + 1, low=p - 1, close=p) for i, p in enumerate((10, 12, 11, 14, 10))]
        with patch("research_backend.app.indicator_engine.time", return_value=1767325800):
            await check(
                client,
                "/research/api/indicators/evaluate",
                body={
                    "source": "DEMO",
                    "symbol": "EURUSD",
                    "timeframe": "M1",
                    "feed_id": "fixture",
                    "dataset_id": "archive",
                    "price_basis": "bid",
                    "candles": bars,
                    "cutoff": 300,
                    "indicators": [{"id": name, "period": 2} for name in ("ema", "rsi", "atr")],
                },
            )
        catalog.list.assert_called_once_with()
        catalog.read.assert_called_once_with("fixture", None)
        catalog.ingest.assert_called_once()
        catalog.publish.assert_called_once_with("mt5", "test", "bid", 100000, "EURUSD", api.Timeframe.M1, 0, 60, [])
        template = "/research/api/ai/packages/{pkg}/download"
        path = template.replace("{pkg}", "PKG-TEST")
        found = await check(client, template, path)
        if found.content != data:
            raise AssertionError("Changed ZIP payload")
        await check(client, template, path.replace("PKG-TEST", "PKG-NONE"), status=404, label="missing")
        archive.write_bytes(b"damaged")
        await check(client, template, path, status=409, label="checksum")
    return {
        "control_commit": "b530621d52aa49ebc4e1df267f49b5718ddd12c1",
        "untrusted_origin": len(operations),
        "allowed": sorted(covered),
        "fixtures": receipts,
    }


def collect():
    with isolated_cli() as register:
        return asyncio.run(replay(register["operations"]))


def main():
    actual = collect()
    expected = json.loads(GOLDEN.read_text(encoding="utf8"))
    if actual != expected:
        bad = sorted(
            k
            for k in set(actual["fixtures"]) | set(expected["fixtures"])
            if actual["fixtures"].get(k) != expected["fixtures"].get(k)
        )
        raise ValueError(f"Legacy fixture drift {bad}")
    print(
        f"Untrusted origin rejected {actual['untrusted_origin']}. Successful operation fixtures {len(actual['allowed'])}."
    )


if __name__ == "__main__":
    main()
