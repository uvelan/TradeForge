from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from research_backend.app import db, operations, ops_backup, ops_policy
from research_backend.app import quote_recording as rec
from scripts import forex_backup
from tradeforge.database import open_database


@pytest.fixture
def profile(tmp_path, monkeypatch):
    root = tmp_path / "source"
    open_database(root).dispose()
    research = root / "research"
    research.mkdir()
    monkeypatch.setattr(db, "DATABASE", research / "tradeforge.sqlite3")
    db.initialize()
    clock = [int(datetime(2026, 12, 12, 11, 59, 59, tzinfo=UTC).timestamp() * 1000)]
    monkeypatch.setattr(rec, "now_ms", lambda: clock[0])
    ops_policy.update(
        ops_policy.Settings(
            revision=0, recovery=True, backup_utc="12:00", template=None
        )
    )
    return root, clock


def test_backup_concurrency_and_relocation(profile, tmp_path, monkeypatch):
    _source, clock = profile
    assert not ops_backup.run()
    clock[0] += 1000
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(lambda _: ops_backup.run(), range(4))) == 1
    assert not ops_backup.run()
    status = operations.health()["latest_backup"]
    assert status["status"] == "VERIFIED", status
    target = next((tmp_path / "source-backups").glob("tf-*"))
    restored = forex_backup.restore(target, tmp_path / "independent")
    monkeypatch.setattr(db, "DATABASE", restored / "research" / "tradeforge.sqlite3")
    assert operations.integrity()["catalogs"] == {"research": "OK", "fixed": "OK"}
    cfg = operations.settings()
    assert cfg["relocated"] and not cfg["backup_utc"] and not cfg["recovery"]


def test_crash_after_publish_is_reconciled(profile, tmp_path):
    _, clock = profile
    clock[0] += 1000
    day, _ = ops_backup.claim()
    assert ops_backup.capture(day) == 2
    assert not ops_backup.run()
    clock[0] += ops_backup.STALE_MS
    assert ops_backup.run()
    assert operations.health()["latest_backup"]["status"] == "VERIFIED"
    assert len(list((tmp_path / "source-backups").glob("tf-*"))) == 1


def test_defers_during_capture_and_bounds_failures(profile, monkeypatch):
    _, clock = profile
    clock[0] += 1000
    key = rec.claim(rec.RecordingConfig(symbols=["EURUSD"]))
    assert not ops_backup.run()
    rec.finish(key, "STOPPED")

    def fail(*a, **kw):
        raise ValueError("disk full")

    monkeypatch.setattr(forex_backup, "create", fail)
    for n in range(3):
        assert ops_backup.run()
        assert not ops_backup.run()
        clock[0] += ops_backup.RETRY_MS
    assert not ops_backup.run()
    last = operations.health()["latest_backup"]
    assert (
        last["status"] == "FAILED"
        and last["attempts"] == 3
        and "disk full" in last["detail"]
    )


def test_existing_damaged_daily_backup_is_never_replaced(profile, tmp_path):
    _, clock = profile
    clock[0] += 1000
    day, _ = ops_backup.claim()
    ops_backup.capture(day)
    target = next((tmp_path / "source-backups").glob("tf-*"))
    (target / forex_backup.MANIFEST).write_text("corrupt", encoding="utf-8")
    clock[0] += ops_backup.STALE_MS
    assert ops_backup.run()
    assert operations.health()["latest_backup"]["status"] == "FAILED"
    assert (target / forex_backup.MANIFEST).read_text() == "corrupt"


def test_unrelated_snapshot_in_reused_storage_location_fails_closed(profile):
    _, clock = profile
    clock[0] += 1000
    day, _ = ops_backup.claim()
    ops_backup.capture(day)
    with db.transaction() as conn:
        conn.execute("DELETE FROM ops_backups")
    assert ops_backup.run()
    assert operations.health()["latest_backup"]["status"] == "FAILED"


def test_orphaned_lease_does_not_block_backup_forever(profile):
    _, clock = profile
    clock[0] += 1000
    key = rec.claim(rec.RecordingConfig(symbols=["EURUSD"]))
    assert not ops_backup.run()
    clock[0] += 46000
    assert ops_backup.run()
    row = db.one("SELECT state,reason FROM quote_recordings WHERE id=?", (key,))
    assert row == {"state": "INTERRUPTED", "reason": "LEASE_EXPIRED"}
    assert operations.health()["latest_backup"]["status"] == "VERIFIED"
