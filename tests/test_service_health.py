"""Independent incident reporting on disposable profiles, with no provider or database."""
import errno
import json
import sqlite3
from datetime import timedelta
from http.client import HTTPConnection
from threading import Thread

import pytest

from scripts import service_health as surface, supervisor
from tradeforge import service_health as health, supervisor_lock as lock


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "host_metrics", lambda _: {
        "free_bytes": 2 * health.LOW_BYTES, "available_bytes": None, "desktop": True})
    return tmp_path / "profile"


def owner(root):
    desired = lock.set_intent(root, "RUNNING", 18080)
    watchdog = supervisor.Watchdog(root, desired)
    watchdog.generation = desired.revision
    return watchdog


def report(root, watchdog, *, age=0, reason="UNKNOWN_CALENDAR", **changes):
    at = health.now() - timedelta(seconds=age)
    row = dict(venue="NSE", state="DEGRADED", reason=reason, queue_depth=0, lag_ms=2000, data_age_ms=None)
    data = dict(version=1, generation=watchdog.generation, heartbeat=at.isoformat(), managed_jobs=True,
                venues=[row], events=[dict(row, at=at.isoformat())])
    lock.write_json(root, "venue-status.json", data | changes)


@pytest.mark.parametrize("error,code", [
    (sqlite3.OperationalError("private credentials"), "DATABASE_UNAVAILABLE"),
    (PermissionError("private credentials"), "STORAGE_BLOCKED"),
    (OSError(errno.ENOSPC, "private credentials"), "LOW_DISK"),
])
def test_child_failure_and_recovery_survive_watchdog_restart(root, error, code):
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        assert health.startup_failure(root, process.generation, error) == code
        retry = (health.now() + timedelta(seconds=30)).isoformat()
        for _ in range(3):
            process.publish("DEGRADED", "API exited", retry)
        view = surface.snapshot(root)
        assert view["service"]["code"] == code and view["service"]["next_retry"] == retry
        assert len(view["history"]) == 1 and view["history"][0]["action"]
        assert "private" not in (root / ".runtime" / "failure.json").read_text()
        resumed = owner(root)
        assert health.service_code(root, "DEGRADED", "API exited", resumed.generation) == "API_EXITED"
        resumed.publish("WARMING", "Waiting")
        resumed.publish("READY", "Both stores ready")
        assert [row["code"] for row in surface.snapshot(root)["history"]] == ["RECOVERED", "WARMING", code]
    view = surface.snapshot(root)
    assert view["service"]["code"] == "NO_WATCHDOG"
    assert "private" not in json.dumps(view)


def test_missing_login_low_disk_and_recovery_are_scoped(root, monkeypatch):
    metrics = dict(free_bytes=health.LOW_BYTES - 1, available_bytes=None, desktop=False)
    monkeypatch.setattr(health, "host_metrics", lambda _: metrics)
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        report(root, process, reason="LOGIN_REQUIRED")
        for _ in range(3):
            process.publish("READY", "Ready")
        result = surface.snapshot(root)
        assert result["service"]["state"] == "READY"
        assert {(i["scope"], i["code"]) for i in result["issues"]} == {
            ("Disk", "LOW_DISK"), ("Windows", "SESSION_DISCONNECTED"), ("NSE", "LOGIN_REQUIRED")}
        assert all(r["action"] for r in result["issues"])
        assert len(result["history"]) == 4
        metrics.update(free_bytes=health.LOW_BYTES, desktop=True)
        process.publish("READY", "Ready")
        assert {"DISK_OK", "SESSION_ACTIVE"} <= {i["code"] for i in surface.snapshot(root)["history"]}


def test_dpapi_failure_never_copies_error_details_to_inbox(root, monkeypatch):
    import ctypes
    from unittest.mock import Mock
    from tradeforge import postgres

    # Simulate decryption failure before any Windows API runs. No saved credentials.
    crypt = Mock()
    crypt.CryptUnprotectData.return_value = 0
    kernel = Mock()
    monkeypatch.setattr(postgres, "_bind_dpapi", lambda: (crypt, kernel))
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda *_args: PermissionError("private profile"), raising=False)
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        with pytest.raises(PermissionError) as failure:
            postgres.protect(b"synthetic", decrypt=True)
        health.startup_failure(root, process.generation, failure.value)
        process.publish("DEGRADED", "API exited")
        report = surface.snapshot(root)
        assert report["service"]["code"] == "LOGIN_REQUIRED"
        assert "private profile" not in json.dumps(report)


def test_scheduler_build_expects_evidence_before_reporting_jobs(root):
    assert supervisor.JOBS_EXPECTED
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        process.publish("READY", "Ready")
        assert supervisor.status(root)["jobs"] == "unknown"
        report(root, process, managed_jobs=False)
        assert supervisor.status(root)["jobs"] == "disabled"
        assert surface.snapshot(root)["jobs"] == "disabled"


def test_only_fresh_matching_venues_report_offline_jobs(root, monkeypatch):
    # Exercise backward compatibility with the earlier observation-only launcher.
    monkeypatch.setattr(supervisor, "JOBS_EXPECTED", False)
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        process.publish("READY", "Ready")
        assert supervisor.status(root)["jobs"] == "disabled"
        for changes in ({"age": 61}, {"age": -5}, {"generation": "other"}, {"venues": []}):
            report(root, process, **changes)
            view = surface.snapshot(root)
            assert view["venues"] == [] and view["jobs"] == supervisor.status(root)["jobs"] == "unknown"
            assert view["issues"][0]["code"] == "VENUE_STALE"
        report(root, process, reason="PRIVATE_TOKEN", managed_jobs="true")
        view = surface.snapshot(root)
        assert view["jobs"] == "unknown" and "PRIVATE_TOKEN" not in json.dumps(view)
        report(root, process)
        process.publish("READY", "Ready")
        view = surface.snapshot(root)
        assert view["jobs"] == supervisor.status(root)["jobs"] == "local only"
        assert view["venues"][0]["queue_depth"] == 0 and view["venues"][0]["data_age_ms"] is None
        assert view["venues"][0]["code"] == "UNKNOWN_CALENDAR"
        process.publish("DEGRADED", "API health failed")
        assert surface.snapshot(root)["jobs"] == supervisor.status(root)["jobs"] == "disabled"
    assert surface.snapshot(root)["venues"] == []
    assert any(r["scope"] == "NSE" for r in surface.snapshot(root)["history"])


def test_local_reader_fails_safely_with_malformed_or_stale_status(root):
    assert surface.snapshot(root)["intent"] == "DISABLED"
    assert not root.exists()
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        stamp = (health.now() - timedelta(seconds=30)).isoformat()
        lock.write_json(root, "status.json", dict(heartbeat=stamp, revision=process.desired.revision))
        lock.write_json(root, "incidents.json", {"items": ["private"]})
        view = surface.snapshot(root)
        assert {i["code"] for i in view["issues"]} == {"STALE_HEARTBEAT", "INBOX_BLOCKED"}
        process.publish("DEGRADED", "private")
        assert "private" not in json.dumps(surface.snapshot(root))
    (root / ".runtime" / "intent.json").write_text("private")
    assert surface.snapshot(root)["service"]["code"] == "STORAGE_BLOCKED"


def test_diagnostic_write_failure_preserves_intent_and_retries(root, monkeypatch):
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        original = lock.write_json

        def disk_full(folder, name, payload):
            if name == "incidents.json":
                raise OSError(errno.ENOSPC, "synthetic")
            original(folder, name, payload)

        with monkeypatch.context() as patch:
            patch.setattr(lock, "write_json", disk_full)
            process.publish("READY", "Ready")
            assert surface.snapshot(root)["issues"][0]["code"] == "INBOX_BLOCKED"
            assert process.running()
        process.publish("READY", "Ready")
        assert surface.snapshot(root)["history"][0]["code"] == "READY"


def test_locked_inbox_retries_all_transitions_and_reports_operator_loss(root):
    with lock.exclusive(root, "watchdog"):
        process = owner(root)
        with lock.exclusive(root, "incidents"):
            process.publish("DEGRADED", "API exited")
            assert supervisor.status(root)["inbox_ok"] is False
        process.publish("READY", "Ready")
        events = surface.snapshot(root)["history"]
        assert [row["code"] for row in events] == ["RECOVERED", "API_EXITED"]
    with lock.exclusive(root, "incidents"):
        assert supervisor.control(root, "pause")["inbox_ok"] is False
    assert lock.intent(root) == "PAUSED"


def test_reading_status_does_not_create_files_or_accept_oversized_intent(root):
    with lock.exclusive(root, "command"):
        lock.set_intent(root, "STOPPED", 8000)
    before = list(root.rglob("*"))
    assert surface.snapshot(root)["service"]["state"] == "STOPPED"
    assert list(root.rglob("*")) == before
    (root / ".runtime" / "intent.json").write_bytes(b"x" * 131073)
    assert surface.snapshot(root)["service"]["code"] == "STORAGE_BLOCKED"


def test_loopback_only_read_only_and_browser_independent(root):
    supervisor.control(root, "pause")
    with surface.server(root) as server:
        assert server.server_address[0] == "127.0.0.1"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def request(path, method="GET", **headers):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    conn.request(method, path, headers=headers)
                    response = conn.getresponse()
                    return response.status, response.read(), response.headers
                finally:
                    conn.close()

            for path in surface.ASSETS:
                assert request(path)[0] == 200
            status, body, headers = request("/status.json")
            assert status == 200 and json.loads(body)["intent"] == "PAUSED"
            assert headers["Cache-Control"] == "no-store" and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
            assert request("/status.json", Host="other.example")[0] == 403
            assert request("/status.json", Origin="https://other.example")[0] == 403
            assert request("/status.json", "POST")[0] >= 400
            assert request("/.runtime/intent.json")[0] == 404
            supervisor.control(root, "stop")
            assert [i["code"] for i in json.loads(request("/status.json")[1])["history"]] == ["STOPPED", "PAUSED"]
        finally:
            server.shutdown()
            thread.join(timeout=5)
    assert lock.intent(root) == "STOPPED"


def test_record_deduplicates_consecutive_identical_incidents_ignoring_timestamp(root):
    base = health.now()
    with lock.exclusive(root, "watchdog"):
        for i in range(health.HISTORY_LIMIT + 20):
            ts = (base + timedelta(seconds=i)).isoformat()
            assert health.record(
                root,
                events=[health.service_event("DEGRADED", "DATABASE_UNAVAILABLE", ts, None)],
                venue_events=[health._event("NSE", "DEGRADED", "DATA_STALE", ts)],
            )
        view = surface.snapshot(root)
        assert len(view["history"]) == 2
        assert {(e["scope"], e["code"]) for e in view["history"]} == {
            ("NSE", "DATA_STALE"),
            ("Service", "DATABASE_UNAVAILABLE"),
        }
        # A genuine transition followed by a repeat records both transitions.
        t1 = (base + timedelta(seconds=300)).isoformat()
        t2 = (base + timedelta(seconds=301)).isoformat()
        assert health.record(root, events=[health.service_event("READY", "READY", t1, None)])
        assert health.record(root, events=[health.service_event("DEGRADED", "DATABASE_UNAVAILABLE", t2, None)])
        codes = [e["code"] for e in surface.snapshot(root)["history"] if e["scope"] == "Service"]
        assert codes == ["DATABASE_UNAVAILABLE", "RECOVERED", "DATABASE_UNAVAILABLE"]


def test_republishing_venue_history_does_not_duplicate_transitions(root):
    stamp = health.now()
    events = [
        health._event("NSE", "WARMING", "AWAITING_ACK", stamp.isoformat()),
        health._event("NSE", "CLOSED", "SESSION_CLOSED", stamp.isoformat()),
        health._event("NSE", "READY", "SESSION_OPEN", (stamp + timedelta(seconds=1)).isoformat()),
    ]
    for report in (events[:2], events, events):
        health.record(root, venue_events=report)
    assert health._history(root) == events
