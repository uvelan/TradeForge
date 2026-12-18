"""Synthetic schedule transfers and recovery with real local receipts and no feeds."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from research_backend.app import db, job_ownership as jobs, operations, ops_backup, ops_policy
from research_backend.app import recording_hub, venue_clock
from research_backend.app.markets import automation, calendar, providers
from scripts import midnight_daily
from tradeforge import supervisor_lock
from tradeforge.database import open_database


class Clock:
    managed = False
    ready = False

    def __init__(self, root):
        self.root = root
        self.set("2026-03-06T03:12:00Z")

    def set(self, stamp):
        self.now = venue_clock.millis(datetime.fromisoformat(stamp))

    def start(self):
        self.managed = self.ready = True


@pytest.fixture
def clock(tmp_path, monkeypatch):
    root = tmp_path / "local"
    open_database(root).dispose()
    (root / "research").mkdir()
    monkeypatch.setattr(db, "DATABASE", root / "research/tradeforge.sqlite3")
    db.initialize()
    clock = Clock(root)
    monkeypatch.setattr(supervisor_lock, "managed", lambda: clock.managed)
    monkeypatch.setattr(supervisor_lock, "worker_allowed", lambda p: p == root and clock.ready)
    monkeypatch.setattr(jobs.quote_recording, "now_ms", lambda: clock.now)
    monkeypatch.setattr(providers, "now", lambda: clock.now)
    for fn in ("client", "env", "load_kite", "read"):
        monkeypatch.setattr(providers, fn, lambda *a, **k: pytest.fail("Provider access"))
    monkeypatch.setattr(midnight_daily, "acquire", lambda *a: pytest.fail("Capture attempted"))
    return clock


def job(job, venue, snapshot=None):
    return next(row for row in (snapshot or jobs.preview())["jobs"]
                if (row["job"], row["venue"]) == (job, venue))


def switch(name, venue, owner="MANAGED"):
    return jobs.transfer(jobs.Transfer(revision=jobs.preview()["revision"], job=name,
                                      venue=venue, owner=owner))


def poll(name, venue):
    return asyncio.run(jobs.poll(name, venue))


def test_transfer_api_manual_only_and_stale_edits(clock):
    app = FastAPI()
    app.include_router(operations.router)
    origin = "http://127.0.0.1:4180"
    url = "/api/operations/jobs"
    with TestClient(app, base_url=origin, client=("127.0.0.1", 4180)) as client:
        snapshot = client.get(url).json()
        assert all(r["owner"] == "LEGACY" for r in snapshot["jobs"])
        assert not job("BACKUP", "LOCAL", snapshot)["transferable"]
        assert not db.rows("SELECT * FROM desk_policy")
        body = dict(revision=snapshot["revision"], job="MIDNIGHT", venue="FX", owner="MANAGED")
        assert client.post(url, json=body).status_code == 403
        client.headers["Origin"] = origin
        with jobs.handoff("MIDNIGHT"):
            assert client.post(url, json=body).status_code == 409
        first = client.post(url, json=body).json()
        assert job("MIDNIGHT", "FX", first)["state"] == "PAUSED"
        assert client.post(url, json=body).status_code == 409
        assert midnight_daily.cycle(capture=True)["state"] == "stopped"
        change = dict(body, revision=first["revision"], owner="LEGACY")
        clock.start()
        assert client.post(url, json=change).status_code == 409
        clock.managed = False
        assert client.post(url, json=change).status_code == 200
        assert len(db.rows("SELECT id FROM desk_report WHERE kind='JOB_HANDOFF'")) == 2


@pytest.mark.parametrize("instant, state, boundary", [
    ("2026-03-08T20:59:59Z", "CLOSED", "2026-03-08T21:00:00Z"),
    ("2026-03-08T21:00:00Z", "OPEN", "2026-03-13T21:00:00Z"),
    ("2026-11-01T21:59:59Z", "CLOSED", "2026-11-01T22:00:00Z"),
    ("2026-11-01T22:00:00Z", "OPEN", "2026-11-06T22:00:00Z"),
])
def test_fx_clock_spring_and_fall(instant, state, boundary):
    result = venue_clock.market(None, "FX", datetime.fromisoformat(instant))
    assert result["state"] == state
    assert result["next_ms"] == venue_clock.millis(datetime.fromisoformat(boundary))
    with pytest.raises(ValueError):
        venue_clock.market(None, "FX", datetime(2026, 1, 1))


@pytest.mark.parametrize("friday, monday", [
    ("2026-03-06T10:05:00Z", "2026-03-09T09:05:00Z"),
    ("2026-10-30T09:05:00Z", "2026-11-02T10:05:00Z"),
])
def test_midnight_once_across_weekend_and_dst(clock, friday, monday):
    switch("MIDNIGHT", "FX")
    clock.set(friday)
    clock.start()
    assert poll("MIDNIGHT", "FX")
    clock.set(monday)
    clock.now -= 1
    assert not poll("MIDNIGHT", "FX")
    clock.now += 1
    assert poll("MIDNIGHT", "FX")
    clock.now += 3_600_000
    assert not poll("MIDNIGHT", "FX")
    assert len(db.rows("SELECT id FROM desk_report WHERE kind='JOB_RESULT'")) == 2


def test_abandoned_lease_fenced_by_readiness_token_and_expiry(clock):
    switch("MIDNIGHT", "FX")
    clock.managed = True
    assert not poll("MIDNIGHT", "FX")
    clock.ready = True
    prior, _ = jobs._claim("MIDNIGHT", "FX")
    assert not poll("MIDNIGHT", "FX")
    clock.ready = False
    assert not jobs._finish(prior, True)
    clock.ready = True
    clock.now += jobs.LEASE_MS
    fresh, _ = jobs._claim("MIDNIGHT", "FX")
    assert not jobs._finish(prior, True)
    assert jobs._finish(fresh, True)
    assert not jobs._finish(fresh, True)
    clock.managed = False
    switch("MIDNIGHT", "FX", "LEGACY")
    switch("MIDNIGHT", "FX")
    clock.start()
    assert not poll("MIDNIGHT", "FX")


def test_backup_late_once_and_old_owner_excluded(clock):
    ops_policy.update(ops_policy.Settings(revision=0, recovery=True, backup_utc="04:00", template=None))
    switch("BACKUP", "LOCAL")
    clock.set("2026-03-06T11:17:00Z")
    assert not ops_backup.run()
    assert not poll("BACKUP", "LOCAL")
    clock.start()
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(lambda _: poll("BACKUP", "LOCAL"), range(3))) == 1
    assert not poll("BACKUP", "LOCAL")
    assert job("BACKUP", "LOCAL")["state"] == "DONE"
    assert db.one("SELECT status FROM ops_backups")["status"] == "VERIFIED"
    assert len(list(clock.root.parent.glob("local-backups/tf-daily-*"))) == 1
    clock.managed = False
    switch("BACKUP", "LOCAL", "LEGACY")
    assert not ops_backup.run()


def test_provider_dependent_and_late_paper_actions_never_run(clock):
    recording_hub.save_schedule(recording_hub.ScheduleUpdate(enabled=True, revision=0))
    ops_policy.update(ops_policy.Settings(revision=0, recovery=True, backup_utc=None, template=None))
    automation.configure(automation.Schedule(venue="NSE", enabled=True, refresh_external=True))
    for name, venue in (("RECORD", "FX"), ("RECOVERY", "FX"), ("PAPER_START", "FX"), ("ROUTINE", "NSE")):
        assert not job(name, venue)["transferable"]
        with pytest.raises(HTTPException):
            switch(name, venue)
    clock.start()
    clock.set("2026-03-06T11:17:00Z")
    assert not poll("RECORD", "FX") and not poll("PAPER_START", "FX")
    assert not db.rows("SELECT * FROM recording_occurrences")
    assert not db.rows("SELECT * FROM ops_starts")


def test_independent_routines_and_late_ist_review(clock):
    for venue in ("NSE", "BSE"):
        automation.configure(automation.Schedule(venue=venue, enabled=True, post_open=True))
        switch("ROUTINE", venue)
    assert automation.claim(automation.Schedule(venue="NSE", enabled=True), "2026-03-06", "PREMARKET") is None
    clock.start()
    clock.set("2026-03-06T07:00:00Z")
    assert not poll("ROUTINE", "NSE")
    clock.set("2026-03-06T15:04:00Z")
    assert job("ROUTINE", "BSE")["state"] == "UNKNOWN"
    assert not poll("ROUTINE", "BSE")
    assert poll("ROUTINE", "NSE")
    assert not poll("ROUTINE", "NSE")
    assert db.rows("SELECT venue,phase FROM routine_claim") == [{"venue": "NSE", "phase": "REVIEW"}]
    calendar.save(calendar.Override(venue="BSE", day="2026-03-06", closed=False, reference="synthetic"))
    assert poll("ROUTINE", "BSE")
    clock.set("2026-03-07T15:04:00Z")
    assert job("ROUTINE", "NSE")["state"] == "CLOSED"
    assert not poll("ROUTINE", "NSE")


def test_edited_routine_is_paused_and_active_claim_cannot_transfer(clock):
    automation.configure(automation.Schedule(venue="NSE", enabled=True))
    switch("ROUTINE", "NSE")
    clock.start()
    clock.set("2026-03-06T03:22:00Z")
    lease, _ = jobs._claim("ROUTINE", "NSE")
    clock.managed = False
    with pytest.raises(HTTPException):
        switch("ROUTINE", "NSE", "LEGACY")
    automation.configure(automation.Schedule(venue="NSE", enabled=True, refresh_external=True))
    clock.start()
    assert not jobs._finish(lease, True)
    assert job("ROUTINE", "NSE")["state"] == "PAUSED"
    assert not poll("ROUTINE", "NSE")


def test_busy_backup_defers_without_exhausting_real_attempts(clock, monkeypatch):
    ops_policy.update(ops_policy.Settings(revision=0, recovery=False, backup_utc="04:00", template=None))
    switch("BACKUP", "LOCAL")
    clock.set("2026-03-06T05:00:00Z")
    clock.start()
    with monkeypatch.context() as patch:
        patch.setattr(ops_backup, "busy", lambda conn: True)
        for _ in range(5):
            assert not poll("BACKUP", "LOCAL")
            assert job("BACKUP", "LOCAL")["state"] == "WAITING"
            clock.now += 30_000
    assert not db.rows("SELECT * FROM ops_backups")
    assert poll("BACKUP", "LOCAL")
    assert db.one("SELECT attempts FROM ops_backups")["attempts"] == 1


def test_loss_of_parent_during_snapshot_prevents_publication(clock, monkeypatch):
    ops_policy.update(ops_policy.Settings(revision=0, recovery=False, backup_utc="04:00", template=None))
    switch("BACKUP", "LOCAL")
    clock.set("2026-03-06T05:00:00Z")
    clock.start()
    snapshot = ops_backup.forex_backup.snapshot

    def interrupt(*args):
        snapshot(*args)
        clock.ready = False

    monkeypatch.setattr(ops_backup.forex_backup, "snapshot", interrupt)
    assert not poll("BACKUP", "LOCAL")
    assert not clock.ready
    assert not list(clock.root.parent.glob("local-backups/tf-daily-*"))
    assert not db.rows("SELECT * FROM desk_report WHERE kind='JOB_RESULT'")


def test_retention_checks_lease_before_publication_then_recovers(clock, monkeypatch):
    rec = jobs.quote_recording
    key = rec.claim(rec.RecordingConfig(mode="TICKS", symbols=["EURUSD"]))
    rec.finish(key, "STOPPED")
    recording_hub.save_schedule(recording_hub.ScheduleUpdate(revision=0, archive_after_days=1))
    switch("RETENTION", "FX")
    clock.now += recording_hub.DAY
    assert not recording_hub.archive_due()
    clock.start()
    export = rec.export_lines

    def expire(info):
        yield from export(info)
        clock.now += jobs.LEASE_MS

    with monkeypatch.context() as patch:
        patch.setattr(rec, "export_lines", expire)
        assert not poll("RETENTION", "FX")
        assert not recording_hub._path(key).exists()
        assert not db.rows("SELECT * FROM recording_archives")
    assert poll("RETENTION", "FX")
    assert recording_hub._path(key).is_file()
    assert not poll("RETENTION", "FX")


def test_missing_midnight_store_does_not_restore_external_capture(clock, monkeypatch):
    switch("MIDNIGHT", "FX")
    monkeypatch.setattr(db, "DATABASE", clock.root / "missing.sqlite3")
    monkeypatch.setattr(midnight_daily, "_legacy_cycle", lambda **kw: pytest.fail("Legacy launch"))
    assert midnight_daily.cycle(capture=True)["state"] == "stopped"
    assert not db.DATABASE.exists()


def test_reconcile_verified_domain_after_lost_scheduler_ack(clock):
    ops_policy.update(ops_policy.Settings(revision=0, recovery=False, backup_utc="04:00", template=None))
    switch("BACKUP", "LOCAL")
    clock.set("2026-03-06T05:00:00Z")
    clock.start()
    lease, _ = jobs._claim("BACKUP", "LOCAL")
    assert ops_backup.run(lease)
    assert not db.rows("SELECT * FROM desk_report WHERE kind='JOB_RESULT'")
    clock.now += ops_backup.STALE_MS
    assert not poll("BACKUP", "LOCAL")
    assert job("BACKUP", "LOCAL")["last"]["state"] == "DONE"
    assert not poll("BACKUP", "LOCAL")
    assert len(db.rows("SELECT * FROM desk_report WHERE kind='JOB_RESULT'")) == 1
    assert db.one("SELECT attempts FROM ops_backups")["attempts"] == 1
