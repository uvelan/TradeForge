"""Targeted W2-A persistence hygiene and concurrency regressions."""
from contextlib import closing
import os
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from research_backend.app import db, job_ownership, lab_worker, recording_hub
from research_backend.app.markets import store
from tradeforge.paper_ledger import PaperLedger
from tradeforge.paper_repository import PaperRepository


def test_upgrade_package_subject_checks_recorded_package_sources(tmp_path):
    target = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(target)) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE trades (id TEXT PRIMARY KEY);
            CREATE TABLE month_replay_manifests (session TEXT PRIMARY KEY);
            CREATE TABLE ai_packages (
                id TEXT PRIMARY KEY,
                trade_id TEXT NOT NULL REFERENCES trades(id),
                plan_version INTEGER NOT NULL,
                knowledge_cutoff TEXT NOT NULL,
                location TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE ai_reviews (
                id TEXT PRIMARY KEY,
                package_id TEXT NOT NULL REFERENCES ai_packages(id)
            );
            CREATE TABLE recorded_package_sources (
                package_id TEXT PRIMARY KEY REFERENCES ai_packages(id),
                replay_session TEXT NOT NULL REFERENCES month_replay_manifests(session)
            );
            INSERT INTO trades VALUES ('t1');
            INSERT INTO ai_packages VALUES ('p1', 't1', 1, '2026-01-01T00:00:00Z', 'loc', 'abc', '2026-01-01T00:00:00Z');
            INSERT INTO recorded_package_sources VALUES ('p1', 'missing-session');
            """
        )
        with pytest.raises(RuntimeError, match="invalid evidence reference"):
            db.upgrade_package_subject(conn)


def test_check_pg_schema_and_desk_report_index(tmp_path, monkeypatch):
    assert db.check_pg_schema(SimpleNamespace()) == []
    queries = []

    def fake_execute(sql):
        queries.append(sql)
        return SimpleNamespace(fetchall=lambda: [("desk_report",), ("desk_policy",)])

    missing = db.check_pg_schema(SimpleNamespace(pg=SimpleNamespace(execute=fake_execute)))
    assert "ai_packages" in missing and "desk_report" not in missing
    assert "pg_class" in queries[0] and "pg_namespace" in queries[0]
    assert "('r', 'p', 'v', 'm')" in queries[0]

    # Real DB/permission errors must propagate (fail-closed).
    broken_pg = SimpleNamespace(execute=lambda _sql: (_ for _ in ()).throw(PermissionError("denied")))
    with pytest.raises(PermissionError, match="denied"):
        db.check_pg_schema(SimpleNamespace(pg=broken_pg))

    monkeypatch.setattr(db, "DATABASE", tmp_path / "idx.sqlite3")
    db.initialize()
    row = db.one(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='desk_report_kind_lookup'"
    )
    assert row and row["name"] == "desk_report_kind_lookup"


def test_tracking_connection_comments_cte_and_release(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "track.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE t(x INTEGER)")

    with db.transaction() as conn:
        conn.execute("-- leading comment\nBEGIN IMMEDIATE")
        assert conn.locked is True
        conn.rollback()
        assert conn.locked is False

        conn.execute("/* block comment */ BEGIN")
        assert conn.locked is False
        conn.execute("WITH a AS (SELECT 1 AS v) SELECT v FROM a").fetchall()
        assert conn.locked is False
        conn.execute("WITH a AS (SELECT 1 AS v) INSERT INTO t SELECT v FROM a")
        assert conn.locked is True
        conn.rollback()
        assert conn.locked is False

        conn.execute("SAVEPOINT sp")
        conn.execute("INSERT INTO t VALUES (2)")
        assert conn.in_transaction and conn.locked is True
        conn.execute("RELEASE sp")
        assert not conn.in_transaction and conn.locked is False

        conn.execute("BEGIN IMMEDIATE")
        conn.execute("SAVEPOINT inner_sp")
        conn.execute("RELEASE inner_sp")
        assert conn.in_transaction and conn.locked is True
        conn.rollback()

        # Inline comments between command keywords and quoted CTE names with ')'.
        conn.execute("BEGIN /* c */ IMMEDIATE")
        assert conn.locked is True
        conn.execute("SAVEPOINT sp_inline")
        conn.execute("ROLLBACK /* c */ TO sp_inline")
        assert conn.in_transaction and conn.locked is True
        conn.rollback()

        conn.execute("BEGIN")
        assert conn.locked is False
        conn.execute("WITH [a)] AS (SELECT 1 AS v) SELECT v FROM [a)]").fetchall()
        assert conn.locked is False
        conn.execute("WITH `a)` AS (SELECT 3 AS v) INSERT INTO t SELECT v FROM `a)`")
        assert conn.locked is True


def test_recording_hub_path_validation_and_posix_fsync(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "research.sqlite3")
    for bad in ("", "../escape", "a/b", "a\\b", "rec.jsonl", "rec id", "x\x00y"):
        with pytest.raises(HTTPException) as exc:
            recording_hub._path(bad)
        assert exc.value.status_code == 400
    valid = recording_hub._path("abc123_XYZ-9")
    assert valid == (tmp_path / "tick-archives" / "abc123_XYZ-9.jsonl").resolve()

    if os.name != "nt" and hasattr(os, "O_DIRECTORY"):
        fsynced = []
        real_fsync = os.fsync
        monkeypatch.setattr(os, "fsync", lambda fd: (fsynced.append(fd), real_fsync(fd))[1])
        recording_hub._fsync_dir(tmp_path)
        assert len(fsynced) == 1


def test_lab_worker_claim_captures_stamp_once_and_loops_on_collision(monkeypatch):
    stamps = iter([1000, 2000, 3000])
    monkeypatch.setattr(lab_worker, "now", lambda: next(stamps))

    seen = {"selects": 0, "updates": 0, "begins": 0}

    class FakeConn:
        def execute(self, sql, args=()):
            if sql == "BEGIN IMMEDIATE":
                seen["begins"] += 1
                return SimpleNamespace(rowcount=0, fetchone=lambda: None)
            if sql.startswith("SELECT"):
                seen["selects"] += 1
                return SimpleNamespace(fetchone=lambda: ("FX-1", 0))
            if sql.startswith("UPDATE"):
                seen["updates"] += 1
                assert args[1] == args[4] == (1000 if seen["updates"] == 1 else 2000)
                return SimpleNamespace(rowcount=0 if seen["updates"] == 1 else 1)
            raise AssertionError(sql)

    from contextlib import contextmanager

    @contextmanager
    def fake_tx():
        yield FakeConn()

    monkeypatch.setattr(db, "transaction", fake_tx)
    assert lab_worker.claim() == ("FX-1", 1)
    assert seen == {"selects": 2, "updates": 2, "begins": 1}


def test_lab_worker_work_reuses_single_connection_for_lease_renewal(monkeypatch):
    tx_opens = {"count": 0}

    class FakeConn:
        in_transaction = True

        def execute(self, sql, _args=()):
            if "UPDATE lab_jobs SET lease_ms" in sql:
                return SimpleNamespace(rowcount=1)
            if "UPDATE lab_jobs" in sql:
                return SimpleNamespace(rowcount=1)
            return SimpleNamespace(rowcount=0, fetchone=lambda: None)

        def commit(self):
            self.in_transaction = False

        def rollback(self):
            self.in_transaction = False

    from contextlib import contextmanager

    @contextmanager
    def fake_tx():
        tx_opens["count"] += 1
        yield FakeConn()

    ticks = iter([0.0, 2.0, 4.0])
    monkeypatch.setattr(lab_worker, "monotonic", lambda: next(ticks, 999.0))
    monkeypatch.setattr(db, "transaction", fake_tx)
    monkeypatch.setattr(lab_worker, "specification", lambda _conn, _k: {"name": "s", "windows": [], "candidates": []})
    monkeypatch.setattr(lab_worker, "results", lambda _conn, _k: {})
    monkeypatch.setattr(lab_worker, "tasks", lambda _spec, done: None if done else (0, "c1"))
    monkeypatch.setattr(lab_worker, "report", lambda _spec, _done: {"metrics": {"trades": 0}})

    def fake_run_trial(_conn, _spec, _idx, _cand, check):
        before = tx_opens["count"]
        check()
        assert tx_opens["count"] == before
        return {"actions": [], "decisions": []}

    monkeypatch.setattr(lab_worker, "run_trial", fake_run_trial)
    lab_worker.work("FX-test", 1)
    # 1: spec/results, 2: current_window update, 3: run_trial+check (reused!), 4: final save
    assert tx_opens["count"] == 4


def test_job_ownership_refund_and_prune_done(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.setattr(db, "DATABASE", tmp_path / "jobs.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)

    lease = {
        "job": "MIDNIGHT",
        "venue": "FX",
        "phase": "SUMMARY",
        "session": "2026-01-01",
        "occurrence": "a" * 64,
        "version": "b" * 64,
        "token": "c" * 32,
        "state": "RUNNING",
        "attempt": 2,
        "until": 2_000_000,
        "last": {"at_ms": 1_000_000, "state": "RUNNING", "reason": "Claimed local work"},
    }
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job_ownership._put(conn, job_ownership._key("MIDNIGHT", "FX"), {"owner": "MANAGED", "version": "b" * 64})
        job_ownership._put(conn, job_ownership._key("MIDNIGHT", "FX") + "/lease", lease)

    monkeypatch.setattr(job_ownership, "_claim", lambda _j, _v: (lease, {}))
    monkeypatch.setattr(job_ownership, "_ready", lambda: False)
    assert asyncio.run(job_ownership.poll("MIDNIGHT", "FX")) is False
    with db.transaction() as conn:
        saved = job_ownership._get(conn, job_ownership._key("MIDNIGHT", "FX") + "/lease")
    assert saved["state"] == "WAITING" and saved["attempt"] == 1

    # _refund must not mutate /lease if ownership switched to LEGACY mid-flight.
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job_ownership._put(conn, job_ownership._key("MIDNIGHT", "FX"), {"owner": "LEGACY"})
        job_ownership._put(conn, job_ownership._key("MIDNIGHT", "FX") + "/lease", lease)
    assert job_ownership._refund(lease) is False
    with db.transaction() as conn:
        still_running = job_ownership._get(conn, job_ownership._key("MIDNIGHT", "FX") + "/lease")
    assert still_running == lease

    # Retention scans past >128 low-hex unexpired entries and never prunes MIDNIGHT markers.
    new_id, old_backup_id, old_midnight_id = "2" * 64, "1" * 64, "3" * 64
    now = 100 * 86_400_000
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)",
            (new_id, "JOB_RESULT", now - 1_000, '{"job":"BACKUP"}'),
        )
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)",
            (old_backup_id, "JOB_RESULT", 1_000, '{"job":"BACKUP"}'),
        )
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)",
            (old_midnight_id, "JOB_RESULT", 1_000, '{"job":"MIDNIGHT"}'),
        )
        for i in range(140):
            job_ownership._put(conn, f"supervisor/done/{i:064x}", new_id)
        job_ownership._put(conn, "supervisor/done/" + "f" * 64, old_backup_id)
        job_ownership._put(conn, "supervisor/done/" + "e" * 64, old_midnight_id)
        removed = job_ownership.prune_done(conn, max_age_ms=1_000, now=now)
        assert removed == 1
        assert job_ownership._get(conn, "supervisor/done/" + "f" * 64) is None
        assert job_ownership._get(conn, "supervisor/done/" + "e" * 64) == old_midnight_id
        assert job_ownership._get(conn, f"supervisor/done/{0:064x}") == new_id

        # after_key must stay inside supervisor/done/* and never scan unrelated keys.
        other_list_id, other_null_id, wrong_kind_id = "4" * 64, "5" * 64, "6" * 64
        conn.execute("INSERT INTO desk_policy VALUES('EVENT_V1/keep','{}')")
        for bad_cursor in ("", "EVENT_V1/"):
            with pytest.raises(ValueError, match="after_key"):
                job_ownership.prune_done(conn, max_age_ms=1_000, now=now, after_key=bad_cursor)
        assert conn.execute("SELECT 1 FROM desk_policy WHERE key='EVENT_V1/keep'").fetchone()

        # Non-dict payloads and wrong desk_report.kind must fail closed (never pruned).
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (other_list_id, "JOB_RESULT", 1_000, "[]"))
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (other_null_id, "JOB_RESULT", 1_000, "null"))
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)",
            (wrong_kind_id, "OTHER_RESULT", 1_000, '{"job":"BACKUP"}'),
        )
        job_ownership._put(conn, "supervisor/done/" + "d" * 64, other_list_id)
        job_ownership._put(conn, "supervisor/done/" + "c" * 64, other_null_id)
        job_ownership._put(conn, "supervisor/done/" + "b" * 64, wrong_kind_id)
        assert job_ownership.prune_done(conn, max_age_ms=1_000, now=now) == 0
        assert job_ownership._get(conn, "supervisor/done/" + "d" * 64) == other_list_id
        assert job_ownership._get(conn, "supervisor/done/" + "c" * 64) == other_null_id
        assert job_ownership._get(conn, "supervisor/done/" + "b" * 64) == wrong_kind_id


def test_paper_repository_read_uses_read_transaction(tmp_path, monkeypatch):
    opening = PaperLedger(symbol="EURUSD", opening_cash_units=500, max_quote_age_ms=2)
    path = tmp_path / "paper.sqlite3"
    repo = PaperRepository(path, opening)
    # Missing file returns opening ledger without creating the database file.
    assert repo.read() == opening
    assert not path.exists()

    # Initialize DB, then confirm read() issues BEGIN rather than BEGIN IMMEDIATE.
    statements = []
    real_connect = sqlite3.connect

    class SpyConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            statements.append(sql.strip().upper())
            return super().execute(sql, *args)

    with closing(real_connect(path)) as conn, conn:
        conn.execute(f"PRAGMA application_id = {0x54504650:d}")
        conn.execute("PRAGMA user_version = 1")
        conn.execute("CREATE TABLE paper_policy (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
        conn.execute("CREATE TABLE paper_events (sequence INTEGER PRIMARY KEY, order_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)")
        conn.execute("INSERT INTO paper_policy VALUES (1, ?)", (repo._opening,))

    monkeypatch.setattr(sqlite3, "connect", lambda p: real_connect(p, factory=SpyConnection))
    assert repo.read() == opening
    assert "BEGIN" in statements
    assert "BEGIN IMMEDIATE" not in statements


def test_recording_hub_duplicate_archive_verifies_outside_write_lock(tmp_path, monkeypatch):
    from hashlib import sha256
    from contextlib import contextmanager

    monkeypatch.setattr(db, "DATABASE", tmp_path / "hub.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
        conn.execute(
            "CREATE TABLE recording_archives(recording_id TEXT PRIMARY KEY, sha256 TEXT, bytes INTEGER, archived_ms INTEGER)"
        )
        conn.execute(
            "CREATE TABLE recorded_ticks(recording_id TEXT, sequence INTEGER)"
        )
        conn.execute("INSERT INTO recorded_ticks VALUES ('rec-1', 1)")

    payload = b'{"tick":1}\n'
    digest = sha256(payload).hexdigest()
    target = recording_hub._path("rec-1")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)

    in_tx = {"active": False}
    verify_states = []
    real_tx = db.transaction
    real_verify = recording_hub._verify_archive_identity

    @contextmanager
    def spy_tx():
        in_tx["active"] = True
        try:
            with real_tx() as conn:
                yield conn
        finally:
            in_tx["active"] = False

    def spy_verify(key, expected_sha256):
        verify_states.append(in_tx["active"])
        return real_verify(key, expected_sha256)

    monkeypatch.setattr(db, "transaction", spy_tx)
    monkeypatch.setattr(recording_hub, "_verify_archive_identity", spy_verify)
    monkeypatch.setattr(
        recording_hub.rec,
        "detail",
        lambda _key: {"id": "rec-1", "state": "COMPLETE", "samples": 1, "ticks": {}},
    )
    monkeypatch.setattr(recording_hub.rec, "export_lines", lambda _info: ['{"tick":1}\n'])
    monkeypatch.setattr(recording_hub.rec, "now_ms", lambda: 1_780_000_000_000)

    row = recording_hub._archive("rec-1")
    assert row["sha256"] == digest
    assert verify_states == [False]
