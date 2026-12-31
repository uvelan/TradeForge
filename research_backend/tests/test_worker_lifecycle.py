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


def test_resistant_worker_and_thread_block_replacement_until_really_finished(tmp_path):
    from threading import Event
    from research_backend.app.worker_lifecycle import ManualWorkers, finish_cleanup, owned_thread
    from tradeforge import supervisor_lock

    async def exercise():
        thread_entered, thread_release = Event(), Event()
        other_ready, other_release, overdue = asyncio.Event(), asyncio.Event(), asyncio.Event()

        def delayed_write():
            thread_entered.set()
            assert thread_release.wait(5)

        async def resistant():
            other_ready.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await other_release.wait()

        async def owner():
            with supervisor_lock.api_owner(tmp_path):
                group = ManualWorkers(0.01, 0.01)
                thread = group.start(owned_thread(delayed_write))
                other = group.start(resistant())
                await other_ready.wait()
                assert await asyncio.to_thread(thread_entered.wait, 2)
                await group.tasks("late", (thread, other), cancel_first=True)
                overdue.set()
                await finish_cleanup(group.join())

        task = asyncio.create_task(owner())
        try:
            await asyncio.wait_for(overdue.wait(), 3)
            task.cancel()
            await asyncio.sleep(0)
            with pytest.raises(supervisor_lock.Busy), supervisor_lock.api_owner(tmp_path):
                pytest.fail("Ownership lost while draining tasks")
            other_release.set()
            await asyncio.sleep(0.02)
            with pytest.raises(supervisor_lock.Busy), supervisor_lock.api_owner(tmp_path):
                pytest.fail("Cancelled wrapper left a writer running")
        finally:
            other_release.set()
            thread_release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        with supervisor_lock.api_owner(tmp_path):
            pass

    asyncio.run(exercise())


def test_shutdown_fences_queued_stream_before_observer_lock_is_available():
    from research_backend.app.markets.rolling import Observer

    async def exercise():
        observer = Observer()
        async with observer.lock:
            shutdown = asyncio.create_task(observer.shutdown())
            await asyncio.sleep(0)
            assert observer.closed
            shutdown.cancel()
            await observer._replace({"enabled": True, "groups": [{"stream_id": "late"}]})
            assert not observer.tasks
        with pytest.raises(asyncio.CancelledError):
            await shutdown
        assert not observer.tasks

    asyncio.run(exercise())


@pytest.mark.parametrize("kind", ["quote", "market"])
def test_late_finalizer_keeps_owner_and_finishes_all_jobs(tmp_path, monkeypatch, kind):
    from threading import Event
    from research_backend.app import quote_recording
    from research_backend.app.markets import capture
    from research_backend.app.worker_lifecycle import ManualWorkers
    from tradeforge import supervisor_lock

    async def exercise():
        entered, release = Event(), Event()
        finished = []
        timed_out = asyncio.Event()

        def finish(key, *args):
            if key == "one":
                entered.set()
                assert release.wait(5)
            finished.append(key)

        if kind == "quote":
            service = quote_recording.QuoteRecorder()
            monkeypatch.setattr(quote_recording, "finish", finish)
        else:
            service = capture.Recorder()
            monkeypatch.setattr(capture.store, "finish", finish)
        service.tasks = {key: asyncio.create_task(asyncio.sleep(10)) for key in ("one", "two")}

        async def shutdown():
            with supervisor_lock.api_owner(tmp_path):
                workers = ManualWorkers(0.05, 0.01)
                await workers.step("recorder", service.shutdown())
                timed_out.set()
                await workers.join()

        task = asyncio.create_task(shutdown())
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            await asyncio.wait_for(timed_out.wait(), timeout=2)
            with pytest.raises(supervisor_lock.Busy), supervisor_lock.api_owner(tmp_path):
                pytest.fail("Released profile while finalizer was still writing")
        finally:
            release.set()
            await task
        assert finished == ["one", "two"]
        with supervisor_lock.api_owner(tmp_path):
            pass

    asyncio.run(exercise())


def test_cancelled_observer_claim_releases_the_exact_committed_generation(monkeypatch):
    from threading import Event
    from research_backend.app.markets import rolling

    async def exercise():
        started, resume = Event(), Event()
        active = {}

        def claim(key, owner, **kwargs):
            assert key not in active
            started.set()
            assert resume.wait(5)
            active[key] = (owner, 23)
            return {"generation": 23, "cursor": 0}

        def release(key, owner, generation):
            assert active.pop(key) == (owner, generation)

        monkeypatch.setattr(rolling.stream_store, "claim", claim)
        monkeypatch.setattr(rolling.stream_store, "release", release)
        observer = rolling.Observer()
        task = asyncio.create_task(observer._observe({}, {"stream_id": "fixture"}, [], (0, 0, 1)))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            await asyncio.sleep(0)
        finally:
            resume.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not active and not observer.owners
        claim("fixture", "replacement")
        release("fixture", "replacement", 23)

    asyncio.run(exercise())


@pytest.mark.parametrize("case", ["market", "quote", "recover", "schedule"])
def test_cancelled_recording_start_cannot_strand_a_claim(monkeypatch, case):
    from threading import Event
    from research_backend.app import quote_recording as rec, recording_hub as hub
    from research_backend.app.markets import capture

    async def exercise():
        started, resume = Event(), Event()
        completed = []

        def delayed(*args):
            started.set()
            assert resume.wait(5)
            return ("new", None) if case == "schedule" else "new"

        def finish(key, state, *_):
            completed.append((key, state))

        monkeypatch.setattr(rec, "finish", finish)
        monkeypatch.setattr(capture.store, "finish", finish)
        if case == "schedule":
            monkeypatch.setattr(hub, "claim_due", delayed)
            run = hub._schedule_loop(rec.QuoteRecorder(), asyncio.Event())
        elif case == "market":
            monkeypatch.setattr(capture, "claim", delayed)
            run = capture.Recorder().start(SimpleNamespace(binding=lambda: None))
        elif case == "recover":
            monkeypatch.setattr(rec, "claim", lambda *_: "new")
            monkeypatch.setattr(rec, "detail", delayed)
            run = rec.QuoteRecorder().start(None, parent="old")
        else:
            monkeypatch.setattr(rec, "claim", delayed)
            run = rec.QuoteRecorder().start(None)
        task = asyncio.create_task(run)
        try:
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
        finally:
            resume.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert completed == [("new", "INTERRUPTED")]

    asyncio.run(exercise())


def test_failed_finalizer_does_not_abandon_other_recordings():
    from research_backend.app.worker_lifecycle import finish_recordings

    attempts = []

    async def finalize(key):
        attempts.append(key)
        if key == "first":
            raise OSError("unavailable")

    with pytest.raises(ExceptionGroup) as caught:
        asyncio.run(finish_recordings(["first", "next"], finalize))
    assert isinstance(caught.value.exceptions[0], OSError)
    assert attempts == ["first", "next"]


@pytest.mark.parametrize("mode", ["failure", "cancel-then-failure", "cancel-then-release-failure"])
def test_cleanup_failures_preserve_cancellation_and_error_cause(mode):
    from research_backend.app.worker_lifecycle import acquire_or_release, finish_cleanup

    async def exercise():
        started, resume = asyncio.Event(), asyncio.Event()

        async def deferred():
            started.set()
            await resume.wait()
            if mode.endswith("release-failure"):
                return "claimed"
            raise OSError("late write failure")

        async def release(key):
            assert key == "claimed"
            raise OSError("release failure")

        task = asyncio.create_task(acquire_or_release(deferred(), release)
                                   if mode.endswith("release-failure") else finish_cleanup(deferred()))
        await started.wait()
        if mode != "failure":
            task.cancel()
            await asyncio.sleep(0)
        resume.set()
        if mode == "failure":
            with pytest.raises(OSError, match="late write failure"):
                await task
        else:
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await task
            assert isinstance(cancelled.value.__cause__, OSError)
            assert task.cancelled()

    asyncio.run(exercise())


def test_rolling_storage_error_during_cancellation_cannot_restart_provider(monkeypatch):
    from research_backend.app.markets import rolling

    async def exercise():
        observer = rolling.Observer()
        entered = asyncio.Event()
        attempts = []

        async def observe(*args):
            attempts.append(1)
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                raise OSError("release failed")

        monkeypatch.setattr(rolling.plans, "inspect", lambda *_: ("OPEN", [], None))
        monkeypatch.setattr(observer, "_observe", observe)
        task = asyncio.create_task(observer._run({}, {"stream_id": "fixture"}))
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        try:
            done, _ = await asyncio.wait([task], timeout=0.3)
            assert task in done and task.cancelled() and attempts == [1]
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())
