"""Real PostgreSQL 16 integration tests consolidating Wave 1-4 regressions (W4-C).

Set TF_PG_DSN to a disposable PostgreSQL 16 **cluster** (not merely a disposable
database on a shared server) with superuser/createdb privileges, because this
fixture configures the canonical cluster-wide roles (tf_app, tf_reader,
tf_migration). Set TF_PG_REQUIRE=1 in CI to fail loudly instead of skipping.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy.pool import QueuePool

from research_backend.app import (
    db,
    event_store,
    historical_strategy_store as hs,
    lab_worker,
    operations,
    recording_hub,
)
from scripts import postgres_migrate
from tradeforge import pg_research, postgres
from tradeforge.pg_research import Research

pytestmark = pytest.mark.pg16


def _require_dsn() -> str:
    dsn = os.environ.get("TF_PG_DSN", "").strip()
    if not dsn:
        if os.environ.get("TF_PG_REQUIRE") == "1":
            pytest.fail("TF_PG_REQUIRE=1 but TF_PG_DSN is not configured for PostgreSQL 16 integration tests")
        pytest.skip("TF_PG_DSN not configured (set TF_PG_DSN to a disposable PG16 database)")
    return dsn


@pytest.fixture(scope="module")
def pg16_env(tmp_path_factory):
    dsn = _require_dsn()
    suffix = uuid4().hex[:10]
    dbname = f"tf_pg16_{suffix}"
    # postgres_migrate.import_store grants directly to the canonical TradeForge roles.
    app_role = "tf_app"
    reader_role = "tf_reader"
    mig_role = "tf_migration"
    role_pw = f"pw_{uuid4().hex}"

    # Verify PostgreSQL 16 server version and create isolated LC_COLLATE 'C' DB.
    with psycopg.connect(dsn, autocommit=True) as admin:
        ver_num = int(admin.execute("SHOW server_version_num").fetchone()[0])
        assert ver_num >= 160000, f"Expected PostgreSQL 16+, got server_version_num={ver_num}"
        for role in (app_role, reader_role, mig_role):
            exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if not exists:
                admin.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{role_pw}'")
            else:
                admin.execute(f"ALTER ROLE {role} LOGIN PASSWORD '{role_pw}'")
        admin.execute(f"ALTER ROLE {reader_role} SET default_transaction_read_only=on")
        admin.execute(f"CREATE DATABASE {dbname} OWNER {mig_role} TEMPLATE template0 LC_COLLATE 'C' LC_CTYPE 'C'")

    conninfo = psycopg.conninfo.conninfo_to_dict(dsn)
    base_kw = {k: v for k, v in conninfo.items() if k not in ("dbname", "user", "password")}

    def open_role(role: str = "app", search_path: str | None = None):
        user = {"app": app_role, "reader": reader_role, "migration": mig_role}[role]
        kw = dict(base_kw, user=user, password=role_pw, dbname=dbname, autocommit=True)
        if search_path:
            kw["options"] = f"-c search_path={search_path},pg_catalog"
        return psycopg.connect(**kw)

    root = tmp_path_factory.mktemp("tf_pg16")
    sqlite_db = root / "research.sqlite3"
    with patch.object(db, "DATABASE", sqlite_db):
        db.initialize()
        with closing(sqlite3.connect(sqlite_db)) as raw:
            raw.executescript(hs.SCHEMA)
            raw.commit()

    with open_role("migration") as mig:
        with mig.transaction():
            mig.execute("CREATE SCHEMA control")
            mig.execute("CREATE TABLE control.identity(instance TEXT PRIMARY KEY, version INTEGER NOT NULL)")
            mig.execute("INSERT INTO control.identity VALUES(%s,%s)", ("test", 1))
            mig.execute("CREATE TABLE control.stores(name TEXT PRIMARY KEY, spec TEXT NOT NULL, report TEXT NOT NULL)")
            mig.execute(f"GRANT USAGE ON SCHEMA control TO {reader_role}, {app_role}")
            mig.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA control TO {reader_role}, {app_role}")
            postgres_migrate.import_store(mig, "research", sqlite_db)
        mig.execute(f"GRANT USAGE ON SCHEMA research TO {app_role}, {reader_role}")
        mig.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA research TO {app_role}")
        mig.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA research TO {app_role}")
        mig.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA research TO {reader_role}")
        assert mig.execute(
            "SELECT datcollate, datctype FROM pg_database WHERE datname = current_database()"
        ).fetchone() == ("C", "C")

    pool = QueuePool(lambda: open_role("app", "research"), pool_size=4, max_overflow=2, recycle=300)
    try:
        with (
            patch.object(postgres, "active", return_value=True),
            patch.object(postgres, "wake", return_value=None),
            patch.object(
                postgres,
                "open_pg",
                side_effect=lambda s, r="app": open_role(r, s if s != "control" else None),
            ),
            patch.object(db, "DATABASE", sqlite_db),
            patch.object(pg_research, "POOL", pool),
        ):
            yield {"sqlite_db": sqlite_db, "open_role": open_role, "pool": pool, "dbname": dbname}
    finally:
        pool.dispose()
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {dbname} WITH (FORCE)")


def test_review_receipt_upgrade_preserves_export_metadata(pg16_env):
    from scripts.upgrade_review_submissions import TABLE, upgrade
    from tradeforge.pg_snapshot import metadata

    with pg16_env["open_role"]("migration", "research") as pg, pg.transaction(force_rollback=True):
        spec, report = metadata(pg, "research")
        expected = spec["tables"].pop(TABLE)
        report.pop(TABLE)
        spec["indexes"] = [ddl for ddl in spec["indexes"] if TABLE not in ddl]
        spec["triggers"] = [t for t in spec["triggers"] if t[1] != TABLE]
        spec["fk"] = [k for k in spec["fk"] if k["table"] != TABLE]
        pg.execute("DROP TABLE research.ai_review_submissions")
        pg.execute("UPDATE control.stores SET spec=%s,report=%s WHERE name='research'",
                   (json.dumps(spec), json.dumps(report)))
        assert upgrade(pg, "test")
        assert not upgrade(pg, "test")
        restored, counts = metadata(pg, "research")
        assert restored["tables"][TABLE] == expected
        assert counts[TABLE] == postgres_migrate.digest_rows(())
        assert len([t for t in restored["triggers"] if t[1] == TABLE]) == 2
        assert pg.execute("SELECT has_table_privilege('tf_app','research.ai_review_submissions','INSERT')").fetchone()[0]
        restored["triggers"].remove(next(t for t in restored["triggers"] if t[1] == TABLE))
        pg.execute("UPDATE control.stores SET spec=%s WHERE name='research'", (json.dumps(restored),))
        with pytest.raises(RuntimeError, match="metadata disagree"):
            upgrade(pg, "test")


def test_pg16_case_completed_true_false_and_multibranch(pg16_env):
    sqlite_db: Path = pg16_env["sqlite_db"]
    with closing(Research(sqlite_db)) as conn:
        conn.execute("BEGIN")
        row_f = conn.execute(
            "SELECT CASE WHEN ?=1 THEN 'NULL' ELSE 'KEEP' END AS a, CASE WHEN ? THEN 'NULL' ELSE 'KEEP' END AS b",
            (False, False),
        ).fetchone()
        assert row_f["a"] == "KEEP" and row_f["b"] == "KEEP"
        row_t = conn.execute(
            "SELECT CASE WHEN ?=1 THEN 'NULL' ELSE 'KEEP' END AS a, CASE WHEN ? THEN 'NULL' ELSE 'KEEP' END AS b",
            (True, True),
        ).fetchone()
        assert row_t["a"] == "NULL" and row_t["b"] == "NULL"
        conn.rollback()

        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO desk_policy(key,payload) VALUES(?,?)", ("pg_cm1", "old"))

        def boom(*args, **kwargs):
            raise AssertionError(f"_legacy_read called unexpectedly on UPDATE CASE: {args!r}")

        with patch.object(Research, "_legacy_read", boom):
            conn.execute(
                "UPDATE desk_policy SET payload=CASE WHEN ? THEN 'first' -- don't break\nWHEN ? THEN 'second' ELSE 'other' END WHERE key=?",
                (False, True, "pg_cm1"),
            )
        assert conn.execute("SELECT payload FROM desk_policy WHERE key=?", ("pg_cm1",)).fetchone()["payload"] == "second"
        conn.rollback()

    assert hs.finish("missing_run", "w1", "COMPLETED", "done") is False


def test_pg16_zero_legacy_reads_on_hot_queries(pg16_env):
    sqlite_db: Path = pg16_env["sqlite_db"]

    def boom(*args, **kwargs):
        raise AssertionError(f"_legacy_read called on hot path: {args!r}")

    with patch.object(Research, "_legacy_read", boom):
        recording_hub.sessions(before=None, archived=False)
        recording_hub.sessions(before=None, archived=True)
        with closing(Research(sqlite_db)) as conn:
            conn.execute("BEGIN")
            operations.feed(conn, int(time.time() * 1000))
            conn.rollback()
        operations.health()
        lab_worker.discover()


def test_pg16_busy_timeout_zero_bounded_contention(pg16_env):
    sqlite_db: Path = pg16_env["sqlite_db"]
    with closing(Research(sqlite_db)) as conn:
        conn.execute("BEGIN")
        conn.execute("PRAGMA busy_timeout=0")
        assert conn.pg.execute("SHOW lock_timeout").fetchone()[0] == "1ms"
        conn.rollback()

    with closing(Research(sqlite_db)) as holder:
        holder.execute("BEGIN IMMEDIATE")
        t0 = time.monotonic()
        with closing(Research(sqlite_db)) as waiter:
            waiter.execute("PRAGMA busy_timeout=0")
            with pytest.raises(sqlite3.OperationalError) as exc_info:
                waiter.execute("BEGIN IMMEDIATE")
            elapsed = time.monotonic() - t0
            assert exc_info.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
            assert elapsed < 2.0, f"Expected fail-fast contention (<2s), got {elapsed:.2f}s"
        holder.rollback()


def test_pg16_executemany_and_poisoned_connection_discard(pg16_env):
    sqlite_db: Path = pg16_env["sqlite_db"]
    with closing(Research(sqlite_db)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        before = conn.total_changes
        cur = conn.executemany(
            "INSERT INTO desk_policy(key,payload) VALUES(?,?)",
            [("pg_em1", "v1"), ("pg_em2", "v2")],
        )
        assert cur.closed is True
        assert cur.rowcount == 2
        assert conn.total_changes - before == 2
        conn.rollback()

    r = Research(sqlite_db)
    r.execute("BEGIN")
    broken_pg = r.pg

    def fail_rollback():
        raise psycopg.OperationalError("simulated rollback failure")

    r.rollback = fail_rollback
    with pytest.raises(psycopg.OperationalError):
        r.close()
    assert broken_pg.closed
    with closing(Research(sqlite_db)) as fresh:
        assert fresh.pg is not broken_pg
        assert fresh.execute("SELECT 1").fetchone()[0] == 1


def test_pg16_check_pg_schema_and_event_emit_writer_guards(pg16_env):
    from fastapi import HTTPException

    sqlite_db: Path = pg16_env["sqlite_db"]
    ev_key = "a" * 64
    rej_key = "b" * 64
    now_ms = int(time.time() * 1000)
    with closing(Research(sqlite_db)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        missing = db.check_pg_schema(conn)
        assert missing == [], f"Expected full research schema present, missing={missing}"
        # Inside BEGIN IMMEDIATE writer lock, event_store.emit must succeed and return sequential record.
        ev = event_store.emit(
            conn,
            key=ev_key,
            stage="PG16_TEST",
            severity="INFO",
            mode="SYSTEM",
            at_ms=now_ms,
        )
        assert ev["seq"] >= 1
        # Idempotent replay with same key & payload returns the same sequence without duplicating.
        replay = event_store.emit(
            conn,
            key=ev_key,
            stage="PG16_TEST",
            severity="INFO",
            mode="SYSTEM",
            at_ms=now_ms,
        )
        assert replay["seq"] == ev["seq"]
        conn.rollback()

    # Without an active write lock, emit must fail closed with 409.
    with closing(Research(sqlite_db)) as conn:
        conn.execute("BEGIN")
        with pytest.raises(HTTPException) as exc_info:
            event_store.emit(
                conn,
                key=rej_key,
                stage="PG16_REJECT",
                severity="INFO",
                mode="SYSTEM",
                at_ms=now_ms,
            )
        assert exc_info.value.status_code == 409
        conn.rollback()


def test_aggregate_projection_equivalence_and_rollback(pg16_env):
    from tradeforge.pg_profile import profile_reads

    key = "test:π%'?"
    with profile_reads() as samples, closing(Research(pg16_env["sqlite_db"])) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO trades(id,symbol,direction,status,created_at,updated_at) "
                     "VALUES(?,'EURUSD','BUY','PLANNED','a','b')", (key,))
        conn.execute("INSERT INTO lab_studies(id,spec,created_at) VALUES(?,'{}','a')", (key,))
        conn.execute("INSERT INTO lab_jobs(study,revision,status,updated_ms) VALUES(?,1,'PAUSED',0)", (key,))
        for i, status in enumerate(("done", "Active", "Ā", "Active", "DONE", "")):
            conn.execute("INSERT INTO archive_page(job,page,payload,status) VALUES(?,?,'{}',?)", (key, i, status))
        for sql, args in [
            ("SELECT status,count(*) n FROM archive_page WHERE job=? GROUP BY status", (key,)),
            ("SELECT status,count(*) n FROM archive_page WHERE job=? GROUP BY status", ("absent",)),
            ("SELECT status,count(*) AS n FROM lab_jobs GROUP BY status", ()),
            ("SELECT COUNT(*) AS total, COUNT(CASE WHEN status='PLANNED' THEN 1 END) AS active FROM trades", ()),
        ]:
            native = conn.execute(sql, args).fetchall()
            assert samples[-1].route == "postgres" and not samples[-1].rows
            projected = conn.execute(sql + " /* compare */", args).fetchall()
            assert samples[-1].route == "projection" and samples[-1].tables == 1
            assert samples[-1].rows and samples[-1].projection_bytes > 0
            assert native == projected
            assert [dict(row) for row in native] == [dict(row) for row in projected]
        conn.rollback()
        assert not conn.execute("SELECT id FROM trades WHERE id=?", (key,)).fetchall()
        assert not conn.execute("SELECT status FROM archive_page WHERE job=?", (key,)).fetchall()
    assert any(s.route == "pool" for s in samples)
    assert any(s.family == "rollback" for s in samples)
    assert key not in repr(samples)
