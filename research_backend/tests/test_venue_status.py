"""Injected-clock evidence with a real local exchange calendar, no network."""
from datetime import datetime, timedelta
import json

import pytest

from research_backend.app import db, venue_status as status
from research_backend.app.markets import calendar
from tradeforge import supervisor_lock as lock


@pytest.fixture
def root(tmp_path, monkeypatch):
    path = tmp_path / "research"
    path.mkdir()
    monkeypatch.setattr(db, "DATABASE", path / "tradeforge.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE desk_policy(key TEXT PRIMARY KEY, payload TEXT)")
    monkeypatch.setattr(lock, "generation", lambda: "a" * 32)
    monkeypatch.setattr(lock, "worker_allowed", lambda root: True)
    monkeypatch.setattr(status.job_ownership, "preview",
                        lambda: {"jobs": [{"owner": "LEGACY", "enabled": True}]})
    return tmp_path


def test_session_boundary_survives_no_browser_and_preserves_independent_evidence(root):
    before = datetime.fromisoformat("2026-02-02T03:44:59+00:00")
    start = status.snapshot(root, before)
    assert [(r["venue"], r["state"]) for r in start["venues"]] == [
        ("FX", "READY"), ("NSE", "CLOSED"), ("BSE", "DEGRADED")]
    assert not start["managed_jobs"]
    assert start["venues"][1]["next_retry"] == "2026-02-02T03:45:00+00:00"
    opened = status.snapshot(root, before + timedelta(seconds=1), start)
    assert len(opened["events"]) == 4
    assert opened["events"][-1]["reason"] == "SESSION_OPEN"
    again = status.snapshot(root, before + timedelta(seconds=10), opened)
    assert again["events"] == opened["events"]
    assert again["heartbeat"] != opened["heartbeat"]
    with lock.api_owner(root, root / "research"):
        lock.write_json(root, "venue-status.json", again)
    assert json.loads(lock.runtime(root, "venue-status.json").read_bytes()) == again


def test_venue_changes_are_bounded_and_never_leak_source_or_failure_text(root, monkeypatch):
    now = datetime.fromisoformat("2026-02-02T04:30:00+00:00")
    previous = None
    for turn in range(55):
        calendar.save(calendar.Override(venue="BSE", day="2026-02-02", closed=bool(turn%2),
                                        reference="private calendar note"))
        previous = status.snapshot(root, now + timedelta(seconds=turn), previous)
    assert len(previous["events"]) == 50
    assert previous["venues"][2]["state"] == "READY"
    assert "private" not in json.dumps(previous)

    def outage(now):
        raise OSError("private connection error")

    monkeypatch.setattr(status, "_calendar", outage)
    monkeypatch.setattr(lock, "generation", lambda: "b" * 32)
    down = status.snapshot(root, now, previous)
    assert len(down["events"]) == 3
    assert {e["reason"] for e in down["events"]} == {"DATABASE_UNAVAILABLE"}
    assert "private" not in json.dumps(down)


def test_no_ack_or_shutdown_never_queries_jobs(root, monkeypatch):
    now = datetime.fromisoformat("2026-02-02T04:30:00+00:00")
    monkeypatch.setattr(lock, "worker_allowed", lambda root: False)
    monkeypatch.setattr(status, "_calendar", lambda _: pytest.fail("Read before acknowledgement"))
    monkeypatch.setattr(status.job_ownership, "preview", lambda: pytest.fail("No preview permitted"))
    waiting = status.snapshot(root, now)
    assert all(v["state"] == "WARMING" for v in waiting["venues"])
    stopped = status.snapshot(root, now, waiting, stopping=True)
    assert all(v["state"] == "STOPPED" for v in stopped["venues"])
    assert not stopped["managed_jobs"]
