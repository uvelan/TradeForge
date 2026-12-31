"""Exercise the API owner and manual shutdown without a provider or a database."""

import asyncio
from types import SimpleNamespace

import pytest


def test_cancellation_during_provider_cleanup_keeps_the_owner_until_all_workers_stop(tmp_path, monkeypatch):
    from research_backend.app import db, main
    from tradeforge import supervisor_lock

    async def exercise():
        entered = asyncio.Event()
        release = asyncio.Event()
        events = []

        async def wait_for_stop(*args):
            stop = next(arg for arg in args if isinstance(arg, asyncio.Event))
            await stop.wait()

        class Service:
            def __init__(self, *args, **kwargs):
                pass

            async def resume(self):
                pass

            async def run(self, stop):
                await stop.wait()

            async def shutdown(self):
                events.append("service")

            async def stop(self):
                events.append("capture")

        class Rolling(Service):
            async def shutdown(self):
                entered.set()
                await release.wait()
                events.append("rolling")

        async def safety():
            events.append("safety")

        monkeypatch.setattr(db, "DATABASE", tmp_path / "fixture.sqlite3")
        monkeypatch.setattr(main, "initialize", lambda: None)
        monkeypatch.setattr(main, "check_store_path", lambda _: None)
        monkeypatch.setattr(supervisor_lock, "managed", lambda: False)
        monkeypatch.setattr(main, "SHUTDOWN_STEP_TIMEOUT", 1.0)
        monkeypatch.setattr(main, "SHUTDOWN_CANCEL_TIMEOUT", 0.1)
        monkeypatch.setattr(main.market_routes.providers, "load_kite", lambda: None)
        monkeypatch.setattr(main.market_routes.providers, "load_upstox", lambda: None)
        monkeypatch.setattr(main, "journal_materialize", lambda: None)
        monkeypatch.setattr(main.market_routes.safety.monitor, "shutdown", safety)
        monkeypatch.setattr(main, "Observer", Rolling)
        monkeypatch.setattr(main.broker_heartbeat, "Monitor", Service)
        for name in ("MarketRecorder", "QuoteRecorder", "CaptureManager", "PaperWorker"):
            monkeypatch.setattr(main, name, Service)
        for name in ("candidate_trials", "shadow_review", "agent_rank", "walk_review", "paper_activation"):
            module = __import__(f"research_backend.app.{name}", fromlist=["Worker"])
            monkeypatch.setattr(module, "Worker", Service)
        for module in (main.connected_forward, main.market_routes.automation,
                       main.market_routes.data_center, main.forward_routes, main.crt_forward,
                       main.lab_worker, main.portfolio_routes, main.operations, main.event_mobile):
            monkeypatch.setattr(module, "supervise", wait_for_stop)
        for name in ("supervise_automation", "supervise_watches", "supervise_recordings",
                     "run_smt_monitor", "supervise_strategy_history"):
            monkeypatch.setattr(main, name, wait_for_stop)

        async def lifespan():
            async with main.lifespan(SimpleNamespace(state=SimpleNamespace())):
                await asyncio.sleep(0)

        before = asyncio.all_tasks()
        owner = asyncio.create_task(lifespan())
        await asyncio.wait_for(entered.wait(), timeout=2)
        try:
            for _ in range(2):
                owner.cancel()
                await asyncio.sleep(0)
                with pytest.raises(supervisor_lock.Busy), supervisor_lock.api_owner(tmp_path):
                    pytest.fail("Released ownership during shutdown")
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await owner
        assert events == ["rolling", "safety", "service", "service", "service", "capture"]
        assert asyncio.all_tasks() <= before
        with supervisor_lock.api_owner(tmp_path):
            pass

    asyncio.run(exercise())
