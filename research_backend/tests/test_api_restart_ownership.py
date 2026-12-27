"""The restart fixture suspends real workers and restores exclusive ownership."""

import pytest
from fastapi.testclient import TestClient

from tradeforge.supervisor_lock import Busy


@pytest.mark.parametrize("fault", ["constructor", "scheduling"])
def test_failed_startup_cannot_leak_tasks(monkeypatch, fault):
    import asyncio
    from fastapi import FastAPI
    from research_backend.app import main, paper_activation

    monkeypatch.setattr(main.market_routes.providers, "load_kite", lambda: None)
    monkeypatch.setattr(main.market_routes.providers, "load_upstox", lambda: None)
    monkeypatch.setattr(main, "journal_materialize", lambda: None)

    def fail():
        raise RuntimeError("activation unavailable")

    scheduled = []
    create = asyncio.create_task

    def schedule(coro):
        if len(scheduled) == 5:
            fail()
        task = create(coro)
        scheduled.append(task)
        return task

    if fault == "constructor":
        monkeypatch.setattr(paper_activation, "Worker", fail)
    else:
        monkeypatch.setattr(asyncio, "create_task", schedule)

    async def exercise():
        before = asyncio.all_tasks()
        with pytest.raises(RuntimeError, match="activation unavailable"):
            async with main.manual_workers(FastAPI()):
                pytest.fail("Incomplete startup yielded")
        leaked = asyncio.all_tasks() - before
        for task in leaked:
            task.cancel()
        assert not leaked
        assert len(scheduled) == (5 if fault == "scheduling" else 0)
        assert all(task.cancelled() for task in scheduled)

    asyncio.run(exercise())


def test_contender_never_probes_active_sqlite_sidecars(client,monkeypatch):
    # Live SQLite writers may unlink a journal while a second process inspects it.
    from research_backend.app import main
    def unstable(_path):
        raise RuntimeError("Concurrent journal inspection")
    with monkeypatch.context() as active:
        active.setattr(main,"check_store_path",unstable)
        with pytest.raises(Busy):
            with TestClient(client.app, base_url="http://127.0.0.1"):
                pytest.fail("Two API owners")
    with client.offline(), monkeypatch.context() as offline:
        offline.setattr(main,"check_store_path",unstable)
        with pytest.raises(RuntimeError,match="Concurrent journal inspection"):
            with TestClient(client.app, base_url="http://127.0.0.1"):
                pytest.fail("Store inspection skipped")
    assert client.get("/api/health").status_code == 200


def test_restart_releases_then_restores_single_owner_after_error(client):
    with pytest.raises(Busy):
        with TestClient(client.app, base_url="http://127.0.0.1"):
            pytest.fail("Two API owners")
    with pytest.raises(ValueError, match="interruption"):
        with client.offline():
            with pytest.raises(RuntimeError, match="offline"):
                client.get("/api/health")
            with TestClient(client.app, base_url="http://127.0.0.1") as replacement:
                assert replacement.get("/api/health").status_code == 200
            raise ValueError("interruption")
    assert client.get("/api/health").status_code == 200
    with pytest.raises(Busy):
        with TestClient(client.app, base_url="http://127.0.0.1"):
            pytest.fail("Original owner was not restored")
    client.close_for_restart()
    with TestClient(client.app, base_url="http://127.0.0.1") as final:
        assert final.get("/api/health").status_code == 200


def test_shutdown_continues_after_error_and_timeout_and_stops_capture_and_history(tmp_path, monkeypatch):
    import asyncio
    from fastapi import FastAPI
    from research_backend.app import main

    monkeypatch.setattr(main, "SHUTDOWN_STEP_TIMEOUT", 0.05)
    monkeypatch.setattr(main, "SHUTDOWN_CANCEL_TIMEOUT", 0.05)
    monkeypatch.setattr(main.market_routes.providers, "load_kite", lambda: None)
    monkeypatch.setattr(main.market_routes.providers, "load_upstox", lambda: None)
    monkeypatch.setattr(main, "journal_materialize", lambda: None)

    events = []
    capture_stops = 0
    history_cancelled = False

    async def noop_supervise(*args, **kwargs):
        stop = args[1] if len(args) > 1 and hasattr(args[1], "wait") else args[0]
        await stop.wait()

    async def failing_supervise(*args, **kwargs):
        stop = args[1] if len(args) > 1 and hasattr(args[1], "wait") else args[0]
        await stop.wait()
        raise RuntimeError("boom in schedule")

    async def hanging_supervise(stop, *args, **kwargs):
        await asyncio.sleep(60)

    async def history_supervise(stop):
        nonlocal history_cancelled
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            history_cancelled = True
            events.append("history_cancelled")
            raise

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            pass

        async def resume(self):
            pass

        async def shutdown(self):
            events.append("shutdown_step")
            raise RuntimeError("shutdown boom")

        async def run(self, stop):
            await stop.wait()

    class FakeCapture:
        async def stop(self):
            nonlocal capture_stops
            capture_stops += 1
            events.append("capture_stop")

    monkeypatch.setattr(main.connected_forward, "supervise", hanging_supervise)
    monkeypatch.setattr(main.market_routes.automation, "supervise", noop_supervise)
    monkeypatch.setattr(main.market_routes.data_center, "supervise", noop_supervise)
    monkeypatch.setattr(main.forward_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main.crt_forward, "supervise", noop_supervise)
    monkeypatch.setattr(main.lab_worker, "supervise", noop_supervise)
    monkeypatch.setattr(main.portfolio_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_automation", noop_supervise)
    monkeypatch.setattr(main, "supervise_watches", noop_supervise)
    monkeypatch.setattr(main.operations, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_recordings", failing_supervise)
    monkeypatch.setattr(main, "run_smt_monitor", noop_supervise)
    monkeypatch.setattr(main, "supervise_strategy_history", history_supervise)
    monkeypatch.setattr(main.event_mobile, "supervise", noop_supervise)
    monkeypatch.setattr(main, "MarketRecorder", FakeWorker)
    monkeypatch.setattr(main, "Observer", FakeWorker)
    monkeypatch.setattr(main, "PaperWorker", FakeWorker)
    monkeypatch.setattr(main, "CaptureManager", FakeCapture)
    monkeypatch.setattr(main.broker_heartbeat, "Monitor", FakeWorker)
    monkeypatch.setattr(main, "QuoteRecorder", FakeWorker)
    monkeypatch.setattr(main.market_routes.safety.monitor, "shutdown", FakeWorker().shutdown)
    for mod_name in ("candidate_trials", "shadow_review", "agent_rank", "walk_review", "paper_activation"):
        mod = __import__(f"research_backend.app.{mod_name}", fromlist=["Worker"])
        monkeypatch.setattr(mod, "Worker", FakeWorker)

    async def exercise():
        test_app = FastAPI()
        before = set(asyncio.all_tasks())
        async with main.manual_workers(test_app):
            assert capture_stops == 0
        after = set(asyncio.all_tasks())
        assert after <= before
        assert capture_stops == 1
        assert history_cancelled is True
        assert events.index("capture_stop") < events.index("history_cancelled")

    asyncio.run(exercise())


def test_mobile_and_routine_cancelled_only_once(monkeypatch):
    import asyncio
    from fastapi import FastAPI
    from research_backend.app import main

    monkeypatch.setattr(main, "SHUTDOWN_STEP_TIMEOUT", 0.5)
    monkeypatch.setattr(main, "SHUTDOWN_CANCEL_TIMEOUT", 0.2)
    monkeypatch.setattr(main.market_routes.providers, "load_kite", lambda: None)
    monkeypatch.setattr(main.market_routes.providers, "load_upstox", lambda: None)
    monkeypatch.setattr(main, "journal_materialize", lambda: None)

    cancel_counts = {"mobile": 0, "routine": 0}

    def make_counting_cancel(name):
        async def worker(*args, **kwargs):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancel_counts[name] += 1
                await asyncio.sleep(0.08)
                raise
        return worker

    async def noop_supervise(*args, **kwargs):
        stop = args[1] if len(args) > 1 and hasattr(args[1], "wait") else args[0]
        await stop.wait()

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            pass

        async def resume(self):
            pass

        async def shutdown(self):
            pass

        async def run(self, stop):
            await stop.wait()

    class FakeCapture:
        async def stop(self):
            pass

    monkeypatch.setattr(main.connected_forward, "supervise", noop_supervise)
    monkeypatch.setattr(main.market_routes.automation, "supervise", make_counting_cancel("routine"))
    monkeypatch.setattr(main.market_routes.data_center, "supervise", noop_supervise)
    monkeypatch.setattr(main.forward_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main.crt_forward, "supervise", noop_supervise)
    monkeypatch.setattr(main.lab_worker, "supervise", noop_supervise)
    monkeypatch.setattr(main.portfolio_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_automation", noop_supervise)
    monkeypatch.setattr(main, "supervise_watches", noop_supervise)
    monkeypatch.setattr(main.operations, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_recordings", noop_supervise)
    monkeypatch.setattr(main, "run_smt_monitor", noop_supervise)
    monkeypatch.setattr(main, "supervise_strategy_history", noop_supervise)
    monkeypatch.setattr(main.event_mobile, "supervise", make_counting_cancel("mobile"))
    monkeypatch.setattr(main, "MarketRecorder", FakeWorker)
    monkeypatch.setattr(main, "Observer", FakeWorker)
    monkeypatch.setattr(main, "PaperWorker", FakeWorker)
    monkeypatch.setattr(main, "CaptureManager", FakeCapture)
    monkeypatch.setattr(main.broker_heartbeat, "Monitor", FakeWorker)
    monkeypatch.setattr(main, "QuoteRecorder", FakeWorker)
    monkeypatch.setattr(main.market_routes.safety.monitor, "shutdown", FakeWorker().shutdown)
    for mod_name in ("candidate_trials", "shadow_review", "agent_rank", "walk_review", "paper_activation"):
        mod = __import__(f"research_backend.app.{mod_name}", fromlist=["Worker"])
        monkeypatch.setattr(mod, "Worker", FakeWorker)

    async def exercise():
        test_app = FastAPI()
        async with main.manual_workers(test_app):
            await asyncio.sleep(0)
        assert cancel_counts == {"mobile": 1, "routine": 1}

    asyncio.run(exercise())


def test_external_cancel_during_shutdown_still_stops_capture_and_history(monkeypatch):
    import asyncio
    from fastapi import FastAPI
    from research_backend.app import main

    monkeypatch.setattr(main, "SHUTDOWN_STEP_TIMEOUT", 0.3)
    monkeypatch.setattr(main, "SHUTDOWN_CANCEL_TIMEOUT", 0.05)
    monkeypatch.setattr(main.market_routes.providers, "load_kite", lambda: None)
    monkeypatch.setattr(main.market_routes.providers, "load_upstox", lambda: None)
    monkeypatch.setattr(main, "journal_materialize", lambda: None)

    entered_connected = asyncio.Event()
    capture_stops = 0
    history_cancelled = False
    connected_task_ref = None

    async def noop_supervise(*args, **kwargs):
        stop = args[1] if len(args) > 1 and hasattr(args[1], "wait") else args[0]
        await stop.wait()

    async def slow_schedule(*args, **kwargs):
        nonlocal connected_task_ref
        connected_task_ref = asyncio.current_task()
        entered_connected.set()
        await asyncio.sleep(60)

    async def history_supervise(stop):
        nonlocal history_cancelled
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            history_cancelled = True
            raise

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            pass

        async def resume(self):
            pass

        async def shutdown(self):
            pass

        async def run(self, stop):
            await stop.wait()

    class FakeCapture:
        async def stop(self):
            nonlocal capture_stops
            capture_stops += 1

    monkeypatch.setattr(main.connected_forward, "supervise", noop_supervise)
    monkeypatch.setattr(main.market_routes.automation, "supervise", noop_supervise)
    monkeypatch.setattr(main.market_routes.data_center, "supervise", noop_supervise)
    monkeypatch.setattr(main.forward_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main.crt_forward, "supervise", noop_supervise)
    monkeypatch.setattr(main.lab_worker, "supervise", noop_supervise)
    monkeypatch.setattr(main.portfolio_routes, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_automation", noop_supervise)
    monkeypatch.setattr(main, "supervise_watches", noop_supervise)
    monkeypatch.setattr(main.operations, "supervise", noop_supervise)
    monkeypatch.setattr(main, "supervise_recordings", slow_schedule)
    monkeypatch.setattr(main, "run_smt_monitor", noop_supervise)
    monkeypatch.setattr(main, "supervise_strategy_history", history_supervise)
    monkeypatch.setattr(main.event_mobile, "supervise", noop_supervise)
    monkeypatch.setattr(main, "MarketRecorder", FakeWorker)
    monkeypatch.setattr(main, "Observer", FakeWorker)
    monkeypatch.setattr(main, "PaperWorker", FakeWorker)
    monkeypatch.setattr(main, "CaptureManager", FakeCapture)
    monkeypatch.setattr(main.broker_heartbeat, "Monitor", FakeWorker)
    monkeypatch.setattr(main, "QuoteRecorder", FakeWorker)
    monkeypatch.setattr(main.market_routes.safety.monitor, "shutdown", FakeWorker().shutdown)
    for mod_name in ("candidate_trials", "shadow_review", "agent_rank", "walk_review", "paper_activation"):
        mod = __import__(f"research_backend.app.{mod_name}", fromlist=["Worker"])
        monkeypatch.setattr(mod, "Worker", FakeWorker)

    async def exercise():
        test_app = FastAPI()

        async def run_lifespan():
            async with main.manual_workers(test_app):
                await asyncio.sleep(0)

        runner = asyncio.create_task(run_lifespan())
        await asyncio.wait_for(entered_connected.wait(), timeout=2)
        await asyncio.sleep(0.02)
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner
        if connected_task_ref is not None and not connected_task_ref.done():
            connected_task_ref.cancel()
            await asyncio.gather(connected_task_ref, return_exceptions=True)
        assert capture_stops == 1
        assert history_cancelled is True

    asyncio.run(exercise())
