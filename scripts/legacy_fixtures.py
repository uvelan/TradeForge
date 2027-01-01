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


READS = [
    "automation/policy",
    "automation/runs",
    "automation/template",
    "backtest",
    "forex-lab/health",
    "forex-lab/library",
    "forex-lab/notices",
    "forex-lab/studies",
    "forex-lab/watch",
    "forex-lab/windows",
    "forex/coverage?start=2026-01-01&end=2026-01-03",
    "historical-strategy-runs/v1?strategy_version_id=fixture",
    "historical-strategy-runs/v1/selections",
    "indicators",
    "indicators/signals",
    "indicators/smt/alerts",
    "indicators/smt/history",
    "journal/choices?field=instrument&after=",
    "journal/page",
    "learning/broker-exercises",
    "learning/coach",
    "learning/reviews",
    "market/arrival/manifests",
    "market/engine/schedule",
    "market/engine/sessions",
    "market/engine/watch/inbox",
    "market/engine/watch/settings",
    "market/imported-deals",
    "market/mt5/heartbeat/history?symbol=EURUSD",
    "market/quote",
    "market/recordings",
    "market/status",
    "overview",
    "market/mt5/symbols",
    "market/mt5/depth?symbol=EURUSD",
    "markets/candidates",
    "markets/candidates/example",
    "markets/candidates/health",
    "markets/captures",
    "markets/cash-rules?venue=NSE",
    "markets/charts/series?venue=NSE&symbol=INFY",
    "markets/daily?venue=NSE&day=2026-01-02",
    "markets/daily/catalog?venue=NSE&symbol=INFY",
    "markets/daily/journal?venue=NSE",
    "markets/daily/overview?venue=NSE&cutoff=2026-01-02",
    "markets/drift?venue=NSE",
    "markets/events",
    "markets/events/preferences",
    "markets/facts?venue=NSE&symbol=INFY&cutoff=1767325800000",
    "markets/forward",
    "markets/fundamentals/company?venue=NSE&symbol=INFY",
    "markets/fundamentals/ratios?venue=NSE&symbol=INFY",
    "markets/fundamentals/statements?venue=NSE&symbol=INFY",
    "markets/history?venue=NSE&symbol=INFY",
    "markets/holdings",
    "markets/holdings/example",
    "markets/indicators/capabilities",
    "markets/investment/example",
    "markets/investment/journal?portfolio=practice",
    "markets/methods",
    "markets/methods/coverage",
    "markets/methods/notes",
    "markets/methods/practice",
    "markets/methods/practice/history",
    "markets/paper-charts?demo=true",
    "markets/paper/lock",
    "markets/premarket?venue=NSE",
    "markets/progress?venue=NSE&day=2026-01-02",
    "markets/research-lab?venue=NSE",
    "markets/schedule?venue=NSE",
    "markets/selection",
    "markets/selection/example",
    "markets/selection/health",
    "markets/sessions?venue=NSE",
    "markets/shadow",
    "markets/shadow/example",
    "markets/shadow/health",
    "markets/strategies/compatibility",
    "markets/strategies/parity",
    "markets/surveillance",
    "markets/tickets?venue=NSE",
    "markets/trends?venue=NSE&symbol=INFY",
    "markets/walk",
    "markets/walk/example",
    "markets/watchlists?venue=BSE",
    "midnight/runs",
    "operations/settings",
    "paper/execution-studies?run=FW-00000000000000000000000000000000&seq=1",
    "paper/forward",
    "paper/forward/review/accounts",
    "paper/forward/sources",
    "paper/forward/template",
    "paper/portfolios",
    "paper/portfolios/sources",
    "paper/portfolios/template",
    "statements",
    "strategies/v1",
    "strategies/v1/capabilities",
    "strategies/v1/templates",
    "strategy-evaluations/v1/runs?strategy_version_id=fixture",
    "strategy-evaluations/v1/selections",
    "three-candle-crt/examples",
    "workspace/search?q=INFY",
]


async def role_matrix(operations, broker):
    """Separate middleware evidence from payload fixtures. Never dispatch a business action here."""
    from research_backend.app import main
    from tradeforge import api, supervisor_lock

    root = api.create_app(broker=broker)
    allowed = {
        "root GET /api/health",
        "root GET /api/datasets",
        "/research GET /research/api/health",
        "/research GET /research/api/datasets",
        "/research GET /research/api/journal",
        "/research GET /research/api/operations/jobs",
    }
    reached = []

    async def probe(scope, receive, send):
        from starlette.responses import Response

        reached.append((scope["method"], scope["path"]))
        await Response(status_code=204)(scope, receive, send)

    results = {}
    for market, app in (("root", root), ("research", main.app)):
        # Build the existing stack again with an inert terminal router. Never
        # replace a bound handler and then count its response as a positive.
        with patch.object(app, "router", probe):
            stack = app.build_middleware_stack()
        transport = httpx.ASGITransport(app=stack)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", trust_env=False) as client:
            for supervised in (False, True):
                with patch.object(supervisor_lock, "managed", return_value=supervised):
                    for key in operations:
                        prefix, method, template = key.split()
                        if market == "research":
                            if prefix != "/research":
                                continue
                            template = template.removeprefix("/research")
                        path = re.sub(r"\{[^}]+\}", "fixture", template)
                        reached.clear()
                        response = await client.request(method, path)
                        if supervised and key not in allowed:
                            if (
                                reached
                                or response.status_code != 403
                                or response.json() != {"detail": "Supervised observation only"}
                            ):
                                raise AssertionError((key, market, "expected denial"))
                        elif response.status_code != 204 or reached != [(method, path)]:
                            raise AssertionError((key, market, "expected dispatch"))
                        results.setdefault(key, {})[market + ("_managed" if supervised else "_local")] = (
                            response.status_code
                        )
    if set(results) != set(operations) or not allowed <= results.keys():
        raise AssertionError("Incomplete policy evidence")
    return results


async def journeys(check, stamp):
    """Mount real handlers on a synthetic portable store. Nothing is submitted to a broker."""
    from uuid import UUID

    from research_backend.app import domain, drawings, main, strategy_routes

    seq = iter(range(1, 100))
    with (
        patch.object(main, "utc_now", return_value=stamp),
        patch.object(drawings, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(domain, "_id", side_effect=lambda prefix: f"{prefix}-{next(seq):012X}"),
        patch.object(strategy_routes, "utc_now", return_value=stamp),
        patch.object(strategy_routes, "uuid4", side_effect=[UUID(int=i) for i in range(10, 30)]),
    ):
        await check("drawings", query="?scope=DEMO:EURUSD:M5")
        await check("drawings", query="?scope=DEMO:EURUSD:M5", body={"items": [], "revision": 0})
        await check(
            "drawings", query="?scope=DEMO:EURUSD:M5", body={"items": [], "revision": 0}, status=409, label="obsolete"
        )
        backtest = await check("backtest/runs", body={}, status=201)
        await check("backtest/runs/{run_id}", values={"run_id": backtest["id"]})
        await check("journal", body={"kind": "Q", "title": "Fixture", "content": "Test question"}, status=201)
        await check("journal/entries/{entry_id}", values={"entry_id": "Q-00001"})
        plan = dict(
            symbol="EURUSD",
            direction="BUY",
            entry="1.12",
            stop="1.11",
            target="1.14",
            equity_usd="10000",
            risk_percent="0.25",
            pip_value_per_lot_usd="10",
            context="Fixture",
            observation="Fixture",
            evidence="Fixture",
            hypothesis="Fixture",
            setup="Fixture",
            trigger="Fixture",
            invalidation="Fixture",
        )
        await check("risk/evaluate", body={"plan": plan})
        for label in ("close", "decline"):
            row = await check("trades", body=plan, status=201, label=label)
            trade = {"uid": row["id"]}
            if label == "close":
                await check("trades/{uid}", values=trade)
                await check("trades/{uid}/revisions", values=trade, body={**plan, "context": "Changed fixture"})
                await check("trades/{uid}/close", values=trade, body={"pnl_usd": 0, "result_r": 0})
            else:
                await check("trades/{uid}/decline", values=trade, body={"reason": "Historical fixture only"})
        root = "strategies/v1"
        definition = strategy_routes.template_v2("bearish")
        await check(root + "/validate", body=definition)
        item = await check(root, body=definition, status=201)
        strategy = {"strategy_id": item["strategy_id"]}
        path = root + "/{strategy_id}"
        await check(path, values=strategy)
        await check(
            path + "/revisions",
            values=strategy,
            status=201,
            body={"expected_version": 1, "definition": {**definition, "name": "Revised test strategy"}},
        )
        await check(path + "/history", values=strategy)
        await check(path + "/compare", values=strategy, query="?from_version=1&to_version=2")
        for action in ("duplicate", "archive"):
            await check(path + "/" + action, values=strategy, status=201, body={"expected_version": 2})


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
    policy = await role_matrix(operations, broker)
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
        if 200 <= status < 300:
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
            patch("research_backend.app.lab_routes.disk_usage", return_value=Mock(free=2**35)),
            patch.object(main, "mt5_connection", return_value={"connected": False}),
            patch.object(main, "mt5_symbols", return_value=[]),
            patch.object(main, "mt5_depth", return_value={"symbol": "EURUSD", "levels": []}),
            patch("research_backend.app.markets.providers.now", return_value=1767325800000),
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
            for path in READS:
                await check(client, "/research/api/" + path.partition("?")[0], "/research/api/" + path)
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

        async def request(template, values=None, query="", **kwargs):
            route = "/research/api/" + template
            response = await check(client, route, route.format(**(values or {})) + query, **kwargs)
            return response.json()

        await journeys(request, stamp)
        archive.write_bytes(b"damaged")
        await check(client, template, path, status=409, label="checksum")
    return {
        "control_commit": "b530621d52aa49ebc4e1df267f49b5718ddd12c1",
        "untrusted_origin": len(operations),
        "policy_sha256": hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
        "allowed": sorted(covered),
        "fixtures": receipts,
    }


def collect():
    with isolated_cli() as register, asyncio.Runner() as loop:
        # Construct the event loop before blocking external effects. Windows
        # implements its internal wakeup pipe using a local socketpair.
        loop.get_loop()
        with (
            patch("socket.socket.connect", side_effect=AssertionError("External connection")),
            patch("socket.getaddrinfo", side_effect=AssertionError("External DNS")),
            patch("socket.socket.bind", side_effect=AssertionError("Listener")),
            patch("subprocess.Popen", side_effect=AssertionError("Child process")),
        ):
            return loop.run(replay(register["operations"]))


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
