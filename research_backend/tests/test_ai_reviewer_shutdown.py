"""Review calls may stall. The paper owner must still be able to drain and exit."""
from threading import Event, Timer
import time

import pytest

from scripts import ai_comparison_models as models


@pytest.mark.parametrize("failed", [1, 2])
def test_thread_start_failure_closes_client_and_stops_started_lane(monkeypatch, failed):
    closed = Event()
    started = []
    start = models.Thread.start

    def fail(thread):
        if len(started) + 1 == failed:
            raise RuntimeError("thread unavailable")
        start(thread)
        started.append(thread)

    monkeypatch.setattr(models.httpx.Client, "close", lambda _: closed.set())
    monkeypatch.setattr(models.Thread, "start", fail)
    with pytest.raises(RuntimeError, match="thread unavailable"):
        models.Reviewers(None, None)
    assert closed.is_set()
    assert all(not thread.is_alive() for thread in started)


def test_shutdown_bounded_with_running_review_and_queued_work(monkeypatch):
    entered, unblock, queued, closed = Event(), Event(), Event(), Event()
    terminal_closed = Event()
    terminal = type("Terminal", (), {"shutdown": staticmethod(terminal_closed.set)})()
    worker = models.Reviewers(terminal, None)
    monkeypatch.setattr(worker.client, "close", closed.set)

    def slow():
        entered.set()
        unblock.wait(5)

    worker.local.submit(slow)
    assert entered.wait(2)
    entered.clear()
    worker.compute.submit(slow)
    assert entered.wait(2)
    pending = worker.local.submit(queued.set)
    timer = Timer(3, unblock.set)
    timer.start()
    try:
        start = time.monotonic()
        worker.shutdown()
        assert time.monotonic() - start < 2
        assert not closed.is_set()
        assert not terminal_closed.is_set()
        assert pending.cancelled()
    finally:
        timer.cancel()
        unblock.set()
    assert closed.wait(2)
    assert terminal_closed.wait(2)
    assert not queued.is_set()


def test_stalled_queue_is_bounded_and_expires_without_approval(monkeypatch):
    entered, unblock = Event(), Event()
    monkeypatch.setattr(models.live, "clock", lambda: 1000)
    worker = models.Reviewers(None, None)

    def slow(facts, name):
        entered.set()
        unblock.wait(4)
        return dict(verdict="PASS")

    monkeypatch.setattr(worker, "_llm", slow)
    records = {str(i):dict(facts=dict(close_ms=1000), context=dict(changes={}), ml={}) for i in range(100)}
    try:
        worker.poll(records)
        assert entered.wait(2)
        assert len(worker.jobs) < len(records)
        assert records["99"]["gemma"]["verdict"] == "SKIP"
        monkeypatch.setattr(models.live, "clock", lambda: 61000)
        worker.poll(records)
        assert all(row["gemma"]["verdict"] == "SKIP" for row in records.values())
        assert not worker.jobs
    finally:
        unblock.set()
        worker.shutdown()
