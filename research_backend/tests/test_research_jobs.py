"""Private, unscheduled routine receipts. No collectors, alerts or external calls."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from research_backend.app import db, job_ownership, research_jobs as jobs, venue_clock
from research_backend.app.markets import automation, providers, store
from research_backend.app.markets.contracts import IST, canonical, digest

DAY = "2025-01-06"
NOW = venue_clock.millis(datetime(2025, 1, 6, 18, 1, tzinfo=IST))


@pytest.fixture
def routine(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "test.sqlite3")
    monkeypatch.setattr(job_ownership.supervisor_lock, "managed", lambda: False)
    monkeypatch.setattr(providers, "now", lambda: NOW)
    spec = automation.Schedule(venue="NSE", enabled=True)
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
        conn.execute("INSERT INTO desk_policy VALUES(?,?)", ("schedule/NSE", canonical(spec.model_dump())))
    return spec


def receipt(spec):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return jobs.intent(conn, spec, "REVIEW", NOW)


def reconcile(key, now=NOW, **kwargs):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return jobs.reconcile(conn, key, now, **kwargs)


def test_opt_in_publication_records_local_status_without_second_delivery(routine):
    spec = routine.model_copy(update={"research_provider": "UPSTOX"})
    automation.configure(spec)
    token = automation.claim(spec, DAY, "REVIEW")
    assert token and jobs.recent("NSE")[0]["action"] == "PENDING"
    result = automation.publish(spec, DAY, "REVIEW", token, {"local": True}, [])
    item, = jobs.recent("NSE")
    assert item["action"] == "DELIVERED" and item["publication"] == result["id"]
    assert reconcile(item["id"])["new"] is False
    assert not jobs.recent("BSE")


def test_late_supervisor_restart_closes_abandoned_premarket_without_collection(routine, monkeypatch):
    from research_backend.app.markets import fundamentals
    spec = automation.configure(routine.model_copy(update={"research_provider": "UPSTOX"}))
    early = venue_clock.millis(datetime(2025, 1, 6, 9, 10, tzinfo=IST))
    monkeypatch.setattr(providers, "now", lambda: early)
    assert automation.claim(spec, DAY, "PREMARKET")
    jobs.reconcile_pending(early)
    assert jobs.recent("NSE")[0]["action"] == "PENDING"

    # Restart outside the original phase, with no new phase to schedule.
    monkeypatch.setattr(providers, "now", lambda: NOW)
    monkeypatch.setattr(fundamentals, "evaluate_alerts", lambda: None)
    monkeypatch.setattr(automation, "due", lambda *_: [])
    stop = asyncio.Event()

    async def finish():
        stop.set()
        return False

    monkeypatch.setattr(automation.acquisition, "consume", finish)
    asyncio.run(asyncio.wait_for(automation.supervise(stop), timeout=5))
    jobs.reconcile_pending(NOW)
    item, = jobs.recent("NSE")
    assert (item["action"], item["reason"]) == ("SKIP", "MISSED_WINDOW")
    assert not db.rows("SELECT id FROM desk_report WHERE kind IN ('ROUTINE_NSE','RESEARCH_LOCAL_ALERT_V2')")


def test_sweep_closes_superseded_schedule_while_claim_is_active(routine):
    spec = automation.configure(routine.model_copy(update={"research_provider": "UPSTOX"}))
    assert automation.claim(spec, DAY, "REVIEW")
    automation.configure(routine)
    jobs.reconcile_pending(NOW + 1)
    item, = jobs.recent("NSE")
    assert (item["action"], item["reason"]) == ("SKIP", "SETTINGS_CHANGED")
    assert reconcile(item["id"], NOW + 2)["new"] is False


def test_failed_previous_session_evidence_never_creates_delivery(routine, monkeypatch):
    spec = automation.configure(routine.model_copy(update={"research_provider": "UPSTOX"}))
    early = venue_clock.millis(datetime(2025, 1, 6, 9, 10, tzinfo=IST))
    monkeypatch.setattr(providers, "now", lambda: early)
    token = automation.claim(spec, DAY, "PREMARKET")
    assert token
    result = automation.publish(spec, DAY, "PREMARKET", token, {"watchlist": {"asof": early}},
                                {"research_v2": "Previous-session evidence unavailable"})
    jobs.reconcile_pending(NOW)
    item, = jobs.recent("NSE")
    assert (item["action"], item["reason"]) == ("SKIP", "RESEARCH_V2_FAILED")
    assert item["publication"] == result["id"]
    assert not db.rows("SELECT id FROM desk_report WHERE kind='RESEARCH_LOCAL_ALERT_V2'")


def test_restart_after_publish_uses_one_committed_receipt(routine):
    key = receipt(routine)
    assert reconcile(key)["action"] == "COLLECT"
    token = automation.claim(routine, DAY, "REVIEW")
    assert token and automation.claim(routine, DAY, "REVIEW") is None
    assert reconcile(key)["action"] == "WAIT"
    result = automation.publish(routine, DAY, "REVIEW", token, {"local": True}, [])
    # No scheduler acknowledgement. Reopen storage well after the lease expires.
    assert receipt(routine) == key
    first = reconcile(key, NOW + 400_000)
    assert first["action"] == "DELIVERED" and first["new"] and first["publication"] == result["id"]
    assert reconcile(key, NOW + 400_001) == dict(first, new=False)
    assert automation.claim(routine, DAY, "REVIEW") is None
    assert len(db.rows("SELECT id FROM desk_report WHERE kind='ROUTINE_NSE'")) == 1


def test_stale_claim_rejected_and_three_attempt_budget_persists(routine, monkeypatch):
    key = receipt(routine)
    old = automation.claim(routine, DAY, "REVIEW")
    for attempt in range(1, 4):
        now = NOW + attempt * 300_000
        monkeypatch.setattr(providers, "now", lambda: now)
        token = automation.claim(routine, DAY, "REVIEW")
        if attempt < 3:
            assert token and token != old
        else:
            assert token is None
        with pytest.raises(HTTPException):
            automation.publish(routine, DAY, "REVIEW", old, {}, [])
    assert reconcile(key, now)["reason"] == "RETRY_LIMIT"
    assert not db.rows("SELECT id FROM desk_report WHERE kind='ROUTINE_NSE'")


def test_changed_settings_reject_old_publication(routine):
    key = receipt(routine)
    token = automation.claim(routine, DAY, "REVIEW")
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload=? WHERE key='schedule/NSE'",
                     (canonical(dict(routine.model_dump(), enabled=False)),))
    with pytest.raises(HTTPException):
        automation.publish(routine, DAY, "REVIEW", token, {}, [])
    assert reconcile(key)["reason"] == "SETTINGS_CHANGED"


def test_managed_generation_and_health_fence(routine, monkeypatch):
    monkeypatch.setattr(job_ownership, "_ready", lambda: True)
    monkeypatch.setattr(job_ownership, "now_ms", lambda: NOW)
    monkeypatch.setattr(job_ownership.ops_policy, "identity", lambda: "test")
    version = digest(["test", "ROUTINE", "NSE", routine.model_dump()])
    lease = dict(job="ROUTINE", venue="NSE", state="RUNNING", token="active", version=version,
                 last={"at_ms": NOW}, until=NOW + 10)
    with db.transaction() as conn:
        key = job_ownership._key("ROUTINE", "NSE")
        job_ownership._put(conn, key, dict(owner="MANAGED", version=version))
        job_ownership._put(conn, key + "/lease", lease)
        assert job_ownership.permits(conn, "ROUTINE", "NSE", lease)
        assert not job_ownership.permits(conn, "ROUTINE", "NSE", dict(lease, token="stale"))
        monkeypatch.setattr(job_ownership, "_ready", lambda: False)
        assert not job_ownership.permits(conn, "ROUTINE", "NSE", lease)


def test_venue_holiday_shortened_window_and_dst(routine, monkeypatch):
    day = datetime.fromisoformat(DAY).date()
    rule = SimpleNamespace(day=DAY, closed=True, breaks=[], start="09:15", end="09:24")
    monkeypatch.setattr(venue_clock.archive_coverage, "_calendar", lambda *_: {day: rule})
    assert reconcile(receipt(routine))["reason"] == "HOLIDAY"
    rule.closed = False
    spec = routine.model_copy(update=dict(post_open=True))
    _, phases = venue_clock.india(None, spec, datetime.fromtimestamp(NOW / 1000, IST))
    _, start, end = next(r for r in phases if r[0] == "OPEN_REVIEW")
    assert end - start == 3 * 60_000
    friday = datetime(2025, 3, 7, 16, tzinfo=UTC)
    _, due, following = venue_clock.midnight(friday)
    assert following - due == 71 * 3600_000


def test_auth_failure_expiry_and_outage_retries(routine):
    assert reconcile(receipt(routine), fault="AUTH_EXPIRED")["reason"] == "AUTH_EXPIRED"
    for fault in ("DISK_FULL", "STORE_UNAVAILABLE", "RATE_LIMIT"):
        assert jobs.retry_policy(fault, 1, NOW, NOW, NOW + 120_000)["until_ms"] == NOW + 60_000
        assert jobs.retry_policy(fault, 1, NOW, NOW, NOW + 60_000)["reason"] == "RETRY_OUTSIDE_WINDOW"
    assert jobs.retry_policy(None, 0, NOW, 0, NOW)["reason"] == "MISSED_WINDOW"
