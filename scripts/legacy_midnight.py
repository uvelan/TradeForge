"""Offline Midnight journeys using the public qualification tape and disposable study ledgers."""

import json
import os
from contextlib import redirect_stdout
from datetime import UTC, datetime
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from scripts.midnight_strategy_fixture import DAY, write_fixture

SYMBOL = "GBPUSD"
CASE = "46784a119dd5b99fd057"
CUTOFF = 1780899120
BROKER = "brokers-mt5"


class Frozen(datetime):
    @classmethod
    def now(cls, tz=UTC):
        # One day after the historical fixture, before the first prospective session.
        return datetime.fromisoformat("2026-06-09T12:00:00+00:00").astimezone(tz)


async def _observation(check, strategy, ticks):
    from research_backend.app import midnight_live

    # Replace only the terminal read with a prefix of the synthetic tape. This date
    # is inside the bundled calendar and cannot trigger a weekly refresh.
    prefix = ticks[ticks[:, 0] <= CUTOFF * 1000]
    market = midnight_live.LiveSession(DAY, prefix, None)
    market.rollover = True
    observed = datetime.fromtimestamp(CUTOFF, UTC)
    ms, bid, ask = map(int, prefix[-1])
    if ms != CUTOFF * 1000:
        raise AssertionError("Missing synthetic observation")
    quote = dict(symbol=SYMBOL, as_of=observed.isoformat(), bid=bid / 100000, ask=ask / 100000, stale=False)
    with patch.object(midnight_live, "snapshot", return_value=(market, CUTOFF, quote, observed)) as reader:
        result = await check(
            "strategies/v1/{strategy_id}/midnight-live", strategy, "?version=1&symbol=" + SYMBOL, label="synthetic"
        )
        reader.assert_called_once_with(SYMBOL, rollover=True, external=False)
    if result["authority"] != "LIVE_OBSERVATION" or result["cutoff"] != CUTOFF or "replay" in result["summary"]:
        raise AssertionError("Unexpected observation authority")


async def _strategy(check, ticks):
    path = "strategies/v1"
    catalog = await check(path + "/templates", label="midnight")
    definition = next(t["definition"] for t in catalog if t["id"] == "midnight-fvg")
    saved = await check(path, body=definition, status=201, label="midnight")
    strategy = {"strategy_id": saved["strategy_id"]}
    await _observation(check, strategy, ticks)
    path += "/{strategy_id}/midnight-runs"
    session = dict(symbol=SYMBOL, day=str(DAY), version=1)
    run = await check(path, strategy, body=session)
    if run["input_kind"] != "fixture" or run["authority"] != "HISTORICAL_SIMULATION":
        raise AssertionError("Unexpected Midnight source")
    if run != await check(path, strategy, body=session, label="retry"):
        raise AssertionError("Midnight retry changed a saved session")
    batch = await check(
        "strategies/v1/{strategy_id}/midnight-batch",
        strategy,
        body=dict(version=1, symbols=[SYMBOL], start=str(DAY), end=str(DAY)),
    )
    if [item["run_id"] for item in batch["sessions"]] != [run["run_id"]]:
        raise AssertionError("Unexpected batch session")
    await check(path, strategy, "?version=1&paged=true")
    path += "/{run_id}"
    key = dict(strategy, run_id=run["run_id"])
    if await check(path, key) != run:
        raise AssertionError("Saved session changed")
    for at in (CUTOFF - 1, CUTOFF):
        frame = await check(path + "/replay", key, f"?at={at}&case={CASE}", label=str(at))
        item = next(c for c in frame["cases"] if c["id"] == CASE)
        if ("plan" in item) != (at == CUTOFF) or any(b["available_at"] > at for b in frame["candles"]):
            raise AssertionError("Unexpected decision visibility")
    query = f"?run_id={run['run_id']}&case_id={CASE}&at="
    await check("midnight-strategy-plan/draft", query=query + str(CUTOFF - 1), status=409, label="early")
    draft = await check("midnight-strategy-plan/draft", query=query + str(CUTOFF))
    if draft["strategy_evidence"]["entry"] != 133040:
        raise AssertionError("Wrong qualified draft")

    path = "midnight/{symbol}/{day}/{variant}"
    key = dict(symbol=SYMBOL, day=str(DAY), variant="strict")
    query = "?run=" + run["input_pin"]["id"]
    action = dict(case=CASE, kind="pass", at=CUTOFF)
    receipt = await check(path, key, query, body=action)
    if receipt != await check(path, key, query, body=action, label="retry"):
        raise AssertionError("Operator decision changed")
    frame = await check(path, key, query + f"&at={CUTOFF}")
    if next(c for c in frame["cases"] if c["id"] == CASE)["operator"] != receipt:
        raise AssertionError("Missing operator decision")


def _write(path, payload):
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = json.dumps(payload, sort_keys=True).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def _adaptive(manifest, stamp, ticks):
    from research_backend.app import db, midnight_calendar
    from research_backend.app import midnight_history as history
    from research_backend.app.midnight_quality import windows
    from research_backend.app.strategy_midnight import rules_for

    root = manifest.parent
    digest = sha256(manifest.read_bytes()).hexdigest()
    feed = history.DEMO
    calendar = root / "calendar.json"
    _write(calendar, dict(schema=1, taxonomy="synthetic", events=[], sources=[], coverage=[]))
    sessions = {f"{SYMBOL}/{DAY}": dict(status="insufficient", extra=[])}
    evidence = _write(
        root / "verified-m1.json", dict(schema=1, feed=feed, quote_manifest_sha256=digest, sessions=sessions)
    )
    cal = midnight_calendar.load_calendar(calendar)
    pins = {name: history.make_pin(digest, cal, name, DAY, DAY, m1_sha=evidence) for name in history.V6_VARIANTS}
    _write(root / "comparison-v6/receipt.json", dict(feed=feed, start=str(DAY), end=str(DAY), pins=pins))
    pin = next(p for p, _ in history.local_runs() if p["workflow"] == "adaptive")
    # The first observed session has no past decisions or verified previous-day volume.
    receipt = json.dumps(dict(pin=pin, synthetic=True))
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO midnight_learning_runs VALUES (?,?,?,?,?,?)",
            (pin["id"], "adaptive", feed, receipt, sha256(receipt.encode()).hexdigest(), stamp),
        )
        conn.execute("INSERT INTO midnight_quality_runs VALUES (?,?,?)", (pin["id"], receipt, stamp))
        cfg = rules_for("adaptive")["variants"]["adaptive"]
        conn.executemany(
            "INSERT INTO midnight_quality_windows VALUES (?,?,?,?,?,?,?,?,?)",
            [(pin["id"], SYMBOL, str(DAY), *window) for window in windows(ticks, DAY, cfg)],
        )
    return pin["id"]


def _studies(run):
    from scripts import midnight_monitor as monitor
    from scripts import midnight_paper

    # Empty order books for a single public session. The real monitor reconciles the
    # three policies and both pairs and registers only against the disposable profile.
    root, roots = monitor.study_root(), monitor.inputs()
    feeds = {name: dict(run=run if name == BROKER else "synthetic-" + name, end=str(DAY)) for name in monitor.FEEDS}
    codes = (monitor.code_hash(), monitor.fingerprint(), monitor.signature())
    for name, folder, code in zip(monitor.STUDIES, roots, codes, strict=True):
        doc = dict(
            candidate=name,
            control="execution",
            code=code,
            automatic_promotion=False,
            pairs=monitor.PAIRS,
            feeds=feeds,
            first_session="2026-06-10",
            registered=Frozen.now().isoformat(),
        )
        registration = _write(folder / "registration.json", doc)
        for broker, info in feeds.items():
            sessions = [
                dict(
                    day=str(DAY),
                    symbol=symbol,
                    run=info["run"],
                    complete=False,
                    cases=[],
                    forward=[],
                    continuation=[],
                    execution=[],
                )
                for symbol in monitor.PAIRS
            ]
            raw = b"".join((json.dumps(s) + "\n").encode() for s in sessions)
            dest = folder / broker
            dest.mkdir()
            (dest / "historical.jsonl").write_bytes(raw)
            ledger = sha256(raw).hexdigest()
            if name == "forward":
                receipt = dict(pin=info["run"], registration=registration, sha256=ledger)
            else:
                receipt = dict(run=info["run"], registration=registration, ledger=ledger)
                if name == "continuation":
                    (dest / "observations.jsonl").write_bytes(b"")
                    receipt["observations"] = sha256(b"").hexdigest()
            _write(dest / "receipt.json", receipt)
    with redirect_stdout(StringIO()):
        monitor.register(root, roots)
        midnight_paper.register(root, roots)


async def exercise(check, stamp):
    from research_backend.app import (
        db,
        midnight_calendar,
        midnight_history,
        midnight_routes,
        research_batches,
        strategy_midnight_runs,
        strategy_routes,
    )
    from scripts import midnight_monitor, midnight_paper

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if not all(
        path.resolve().is_relative_to(root)
        for path in (db.DATABASE, midnight_history.HISTORY, midnight_monitor.study_root(), *midnight_monitor.inputs())
    ):
        raise RuntimeError("Midnight study escaped isolated storage")
    from research_backend.app.midnight_market import Market

    if midnight_history.HISTORY.exists():
        raise RuntimeError("Expected disposable Midnight storage")
    manifest = write_fixture(midnight_history.HISTORY)
    ticks, _ = Market(manifest.parent, json.loads(manifest.read_bytes()), SYMBOL).load(DAY)
    with (
        patch.dict(
            os.environ,
            TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST=str(manifest),
            TRADEFORGE_MIDNIGHT_QUOTES=str(manifest.parent),
        ),
        patch.object(midnight_calendar, "QUOTE_MANIFEST", manifest),
        patch.object(strategy_routes, "uuid4", side_effect=[UUID(int=8401), UUID(int=8402)]),
        patch.object(strategy_routes, "utc_now", return_value=stamp),
        patch.object(strategy_midnight_runs, "utc_now", return_value=stamp),
        patch.object(midnight_routes, "utc_now", return_value=stamp),
        patch.object(strategy_midnight_runs, "datetime", Frozen),
        patch.object(research_batches, "datetime", Frozen),
        patch.object(midnight_monitor, "datetime", Frozen),
        patch.object(midnight_paper, "datetime", Frozen),
    ):
        await _strategy(check, ticks)
        run = _adaptive(manifest, stamp, ticks)
        learning = await check("midnight/learning", query="?workflow=execution&symbol=" + SYMBOL)
        if learning["summary"]["windows"] != 60:
            raise AssertionError("Unexpected quality window count")
        query = "?broker=" + BROKER + "&symbol=" + SYMBOL
        await check("midnight-monitor/performance", query=query, status=409, label="absent")
        _studies(run)
        for name in ("monitor", "regime"):
            path = "midnight-" + name + "/performance"
            for scope in ("historical", "prospective"):
                result = await check(path, query=query + "&scope=" + scope, label=scope)
                if result["sessions"] != int(scope == "historical") or result.get("live_execution"):
                    raise AssertionError("Unexpected Midnight population")
        for name in ("regime", "continuation"):
            result = await check(
                "midnight-" + name + "/{symbol}/{day}/adaptive", dict(symbol=SYMBOL, day=str(DAY)), "?run=" + run
            )
            if result["coverage"]["m1"]["status"] != "insufficient" or result["policy"] != name:
                raise AssertionError("Unexpected adaptive evidence")
