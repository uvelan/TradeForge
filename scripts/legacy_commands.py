"""Test legacy command acceptance. Worker launch is intercepted before scheduling."""

import os
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID


async def inline(fn, *args, **kwargs):
    return fn(*args, **kwargs)


async def claim(action, cleanup):
    return await action


async def _requests(check, now):
    from research_backend.app import arrival_capture as arrivals
    from research_backend.app import db, main
    from research_backend.app import quote_recording as quotes
    from research_backend.app.markets import capture, providers

    # Replace only the modules' launch boundary. Close coroutine objects
    # before they ever reach an event loop. Real claim rows are released below.
    requests = []

    def discard(coro):
        requests.append(coro.cr_code.co_name)
        coro.close()
        return Mock()

    scheduler = SimpleNamespace(create_task=discard, to_thread=inline)
    timer = arrivals.CaptureClock(wall=lambda: now * 1000000, monotonic=lambda: 0)
    manager = arrivals.CaptureManager(clock_factory=lambda: timer)
    recorder = quotes.QuoteRecorder()
    desk = capture.Recorder()
    with (
        patch.object(main.app.state, "arrival_capture", manager, create=True),
        patch.object(main.app.state, "quote_recorder", recorder, create=True),
        patch.object(main.app.state, "markets_recorder", desk, create=True),
        patch.object(arrivals, "asyncio", scheduler),
        patch.object(quotes, "asyncio", scheduler),
        patch.object(capture, "asyncio", scheduler),
        patch.object(quotes, "acquire_or_release", claim),
        patch.object(capture, "acquire_or_release", claim),
        patch.object(quotes, "owned_thread", inline),
        patch.object(quotes, "now_ms", return_value=now),
        patch.object(providers, "env", side_effect=lambda k: "dummy" if k == "UPSTOX_ACCESS_TOKEN" else ""),
        patch.object(arrivals, "uuid4", return_value=UUID(int=4401)),
        patch.object(quotes, "uuid4", return_value=UUID(int=4402)),
        patch.object(capture, "uuid4", return_value=UUID(int=4403)),
    ):
        await check(
            "market/arrival/capture/start", body=dict(symbols=["AUDUSD"], timeframe="M5"), label="launch-intercepted"
        )
        arrivals.release(manager.worker.sessions.values())
        manager.worker = None
        await check(
            "market/recordings", body=dict(symbols=["AUDUSD"], minutes=1), status=201, label="launch-intercepted"
        )
        quotes.finish(UUID(int=4402).hex, "STOPPED", "OPERATOR")
        recorder.tasks.clear()
        spec = dict(venue="NSE", symbols=["TEST"], source="UPSTOX", isins={"TEST": "INE000A01001"}, minutes=1)
        result = await check("markets/captures", body=spec, status=201, label="launch-intercepted")
        capture.store.finish(result["id"], "STOPPED", "No task scheduled", now)
        desk.tasks.clear()
        if (
            db.one("SELECT 1 FROM arrival_leases")
            or db.one("SELECT 1 FROM quote_recordings WHERE state='RUNNING'")
            or db.one("SELECT 1 FROM market_capture WHERE state='RUNNING'")
        ):
            raise AssertionError("Recording claim remained active")
        if requests != ["run", "_run", "run"]:
            raise AssertionError("Unexpected launch requests")


async def _inventory(check):
    from research_backend.app.markets import data_center as center
    from scripts import ai_features as ft

    root = Path(os.environ["TRADEFORGE_STORAGE"]) / "dormant-control-input"
    start, end = date(2020, 1, 1), date(2024, 12, 31)
    rows = [dict(symbol=s, month=f"{month:%Y-%m}") for month in ft.months(start, end) for s in ft.SYMBOLS]
    center.save(
        root / "index.json",
        dict(feed=ft.FEED, running=False, errors=[], start=str(start), end=str(end), total=len(rows), done=rows),
    )
    with patch.object(center, "ROOT", root), patch.object(center, "launch", return_value=True) as submit:
        await check("markets/data-center/sync", body={}, label="launch-intercepted")
        submit.assert_called_once_with()
        submit.reset_mock()
        await check("markets/data-center/train", body={"target_r": 2}, label="launch-intercepted")
        submit.assert_called_once_with(training=True, target_r=2)


async def _stop(check, now):
    from research_backend.app import db, event_store, main, paper_desk
    from research_backend.app import paper_activation as filters
    from research_backend.app.markets import rolling
    from research_backend.app.markets import stream_plan as plans
    from research_backend.app.markets.contracts import canonical, digest

    # Preload offline historical states with no lanes, identities, funds,
    # instruments or schedules. The only requested transitions are stop/disable.
    observer = rolling.Observer()
    with (
        patch.object(event_store, "_binding", return_value=None),
        patch.object(main.app.state, "paper_worker", SimpleNamespace(health="OFF"), create=True),
        patch.object(main.app.state, "rolling", observer, create=True),
        patch.object(plans, "_profile", return_value="fixture"),
        patch.object(rolling, "owned_thread", inline),
    ):
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = dict(plans.EMPTY, enabled=True, profile="fixture", started_ms=now - 1000)
            old.pop("revision")
            key = digest([plans.KEY, old])
            conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, plans.KEY, now - 1000, canonical(old)))
            conn.execute(
                "INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (plans.KEY, canonical(dict(old, revision=key)))
            )
            paused = paper_desk.save(conn, dict(paper_desk.EMPTY, state="PAUSED"), "PAUSE", now - 1000)
            revision = filters._save(conn, dict(filters._state(conn), enabled=True, enabled_at=now - 1000), now - 1000)
        filtered = await check("markets/activation", body=dict(revision=revision, action="DISABLE"), label="stopped")
        stopped = await check(
            "markets/paper-controls", body=dict(revision=paused["revision"], action="EMERGENCY"), label="stopped"
        )
        plan = await check("markets/rolling", body=dict(revision=key, action="STOP"), label="stopped")
        if filtered["enabled"] or stopped["state"] != "EMERGENCY" or plan["enabled"] or observer.tasks:
            raise AssertionError("Historical fixture was not stopped")


async def exercise(check, stamp):
    from research_backend.app.markets import providers

    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    from scripts.legacy_offline_fx import _memory_profile

    with _memory_profile(), patch.object(providers, "now", return_value=now):
        await _requests(check, now)
        await _inventory(check)
        await _stop(check, now)
        await _transfer(check, now)
        await _queue(check)
        await _resolve(check)


async def _transfer(check, now):
    from research_backend.app import db, ops_policy
    from research_backend.app import job_ownership as jobs

    with patch.object(ops_policy, "identity", return_value="fixture"), patch.object(jobs, "now_ms", return_value=now):
        # Historical owner mismatch, with the associated routine disabled.
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            jobs._put(conn, jobs._key("ROUTINE", "BSE"), dict(owner="MANAGED", version="obsolete"))
        current = jobs.preview()
        command = dict(revision=current["revision"], job="ROUTINE", venue="BSE", owner="LEGACY")
        result = await check("operations/jobs", body=command, label="return-disabled")
        (row,) = (j for j in result["jobs"] if j["job"] == "ROUTINE" and j["venue"] == "BSE")
        if row["enabled"] or row["owner"] != "LEGACY" or result["managed"]:
            raise AssertionError("A schedule was activated")
        await check("operations/jobs", body=command, status=409, label="stale-transfer")


async def _queue(check):
    from research_backend.app.markets import data_center as center
    from research_backend.app.markets import providers

    target = Path(os.environ["TRADEFORGE_STORAGE"]) / "fixture-queue.json"
    day = date(2025, 1, 2)
    with (
        patch.object(center, "window", return_value=(day, day)),
        patch.object(center, "india_job", target),
        patch.object(providers, "env", side_effect=lambda k: "fixture" if k == "UPSTOX_ACCESS_TOKEN" else ""),
    ):
        result = await check(
            "markets/data-center/india",
            body=dict(venue="NSE", symbol="TSTCASE", isin="INE000A01003"),
            label="memory-only",
        )
        receipt = await check(
            "markets/archive/queue/{job}/{action}",
            values=dict(job=result["job"], action="cancel"),
            query="?venue=NSE",
            body={},
            label="cancel-memory",
        )
        if receipt["follow"]["enabled"] or receipt["counts"] != [dict(status="CANCELLED", n=1)]:
            raise AssertionError("Synthetic queue did not stop")


async def _resolve(check):
    from research_backend.app import db

    row = db.one("SELECT id FROM desk_forward WHERE session=? AND status='HALTED'", ("a" * 32,))
    if not row:
        raise AssertionError("Expected the closed manual example")
    await check("markets/paper/emergency", body={}, label="before-resolution")
    outcome = await check("markets/paper/resolve", body=dict(account=row["id"], reason="Synthetic flat book"))
    if outcome != {"status": "RECONCILED", "routing": False}:
        raise AssertionError("Expected a synthetic reconciliation without dispatch")
