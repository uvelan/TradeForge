"""Read-only health views and independent local supervisors for opt-in jobs."""

import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import disk_usage

from fastapi import APIRouter, HTTPException, Request

from .worker_lifecycle import owned_thread
from . import automation_routes, db, job_ownership, ops_backup, ops_policy
from . import quote_recording as recorder
from .forward_engine import GAP
from .recording_lease import LEASE_MS

router = APIRouter(prefix="/api/operations")
log = logging.getLogger(__name__)


@router.get("/jobs")
def jobs():
    return job_ownership.preview()


@router.post("/jobs")
def migrate_job(request: Request, update: job_ownership.Transfer):
    from .markets.routes import ORIGINS
    if (request.url.hostname not in {"localhost", "127.0.0.1"}
            or not request.client or request.client.host not in {"127.0.0.1", "::1"}
            or request.headers.get("origin") not in ORIGINS
            or request.headers.get("content-type", "").split(";")[0] != "application/json"
            or getattr(request.app.state, "desk_preview", False)):
        raise HTTPException(403, "Use a trusted local terminal tab")
    return job_ownership.transfer(update)


@router.get("/settings")
def settings():
    with db.transaction() as conn:
        return ops_policy.policy(conn)


@router.post("/settings")
def save(update: ops_policy.Settings):
    try:
        if update.backup_utc:
            ops_backup.locations()
        return ops_policy.update(update)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)[:200]) from exc


def _status_counts(conn, table):
    pg = getattr(conn, "pg", None)
    sql = f"SELECT status,count(*) FROM {table} GROUP BY status"
    if pg is not None:
        import psycopg
        from tradeforge.pg_research import translate
        try:
            with pg.cursor() as cur:
                cur.execute(sql)
                return dict(cur.fetchall())
        except psycopg.Error as error:
            translate(error)
    return dict(conn.execute(sql))


def _templates(conn):
    pg = getattr(conn, "pg", None)
    if pg is not None:
        import psycopg
        from tradeforge.pg_research import translate
        sql = """SELECT f.id,
                f.spec::jsonb #>> '{request,name}' AS name,
                f.spec::jsonb #>> '{feed}' AS feed
            FROM forward_runs f JOIN forward_heads h ON f.id=h.run
            WHERE f.mode='BACKTEST' AND h.status='COMPLETE' AND h.error IS NULL
              AND CASE WHEN jsonb_typeof(h.state::jsonb -> 'closed') = 'number'
                       THEN (h.state::jsonb ->> 'closed')::numeric > 0
                       ELSE false END
            ORDER BY f._tf_rowid DESC LIMIT 50"""
        try:
            with pg.cursor() as cur:
                cur.execute(sql)
                return [{"id": r[0], "name": r[1], "feed": r[2]} for r in cur.fetchall()]
        except psycopg.Error as error:
            translate(error)
    return [
        dict(r)
        for r in conn.execute("""SELECT f.id,json_extract(f.spec,'$.request.name') AS name,
            json_extract(f.spec,'$.feed') AS feed FROM forward_runs f JOIN forward_heads h ON f.id=h.run
            WHERE f.mode='BACKTEST' AND h.status='COMPLETE' AND h.error IS NULL
              AND json_extract(h.state,'$.closed')>0 ORDER BY f.rowid DESC LIMIT 50""")
    ]


def feed(conn, stamp):
    rowid = "_tf_rowid" if getattr(conn, "pg", None) is not None else "rowid"
    r = conn.execute(f"""SELECT r.*,t.cursor_ms,t.parent_id,t.duplicates,t.empty_reads,t.retries,t.last_error
        FROM quote_recordings r LEFT JOIN tick_runs t ON t.recording_id=r.id ORDER BY r.{rowid} DESC LIMIT 1""").fetchone()
    if not r:
        return None
    key = r["id"]
    lanes = []
    tick = r["cursor_ms"] is not None
    for symbol in json.loads(r["symbols"]):
        if tick:
            point = conn.execute(
                """SELECT market_utc_ms,received_utc_ms,'CURRENT' FROM recorded_ticks
                WHERE recording_id=? AND symbol=? ORDER BY market_utc_ms DESC,ordinal DESC LIMIT 1""",
                (key, symbol),
            ).fetchone()
        else:
            point = conn.execute(
                """SELECT market_utc_ms,received_utc_ms,quality FROM quote_samples WHERE
                recording_id=? AND sequence>? AND symbol=? ORDER BY sequence DESC LIMIT 1""",
                (key, r["samples"] - 8, symbol),
            ).fetchone()
        age = stamp - point[0] if point and point[0] is not None else None
        status = point[2] if point else "WAITING"
        if status == "CURRENT":
            if age is None or age < 0 or point[1] > stamp or point[1] < point[0]:
                status = "CLOCK_ERROR"
            elif age > GAP:
                status = "STALE"
        lanes.append({"symbol": symbol, "age_ms": age, "quality": status})
    heartbeat = stamp - r["heartbeat_ms"]
    if r["state"] != "RUNNING":
        status = r["state"]
    elif heartbeat < 0 or heartbeat >= LEASE_MS:
        status = "LEASE_INVALID"
    elif r["last_error"]:
        status = "RETRYING"
    elif r["parent_id"]:
        status = "RECOVERY"
    elif all(lane["quality"] == "CURRENT" for lane in lanes):
        status = "CURRENT"
    else:
        status = "DEGRADED"
    return {
        "id": key,
        "status": status,
        "heartbeat_ms": heartbeat,
        "feed": r["feed_id"],
        "lanes": lanes,
        "mode": "TICKS" if tick else "SAMPLES",
        "parent": r["parent_id"],
        "reason": r["reason"] or r["last_error"],
        "duplicates": r["duplicates"],
        "samples": r["samples"],
        "missed": r["missed_polls"],
        "empty": r["empty_reads"],
        "retries": r["retries"],
    }


@router.get("/health")
def health():
    stamp = recorder.now_ms()
    path = Path(db.DATABASE)
    from tradeforge.postgres import active, open_pg
    size = path.stat().st_size
    if active(path, "research"):
        with open_pg("research","reader") as pg:
            size = pg.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    try:
        _, directory = ops_backup.locations()
        backup_dir = directory.name
    except (OSError, ValueError):
        backup_dir = None
    with db.transaction() as conn:
        conn.execute("BEGIN")

        def latest(sql):
            row = conn.execute(sql).fetchone()
            return dict(row) if row else None

        rowid = "_tf_rowid" if getattr(conn, "pg", None) is not None else "rowid"
        return {
            "at_ms": stamp,
            "recording": feed(conn, stamp),
            "free_bytes": disk_usage(path.parent).free,
            "db_bytes": size,
            "backup_dir": backup_dir,
            "latest_backup": latest(
                "SELECT day,status,attempts,updated_ms,detail FROM ops_backups ORDER BY day DESC LIMIT 1"
            ),
            "latest_start": latest(
                f"SELECT * FROM ops_starts ORDER BY {rowid} DESC LIMIT 1"
            ),
            "watching": automation_routes.latest(conn)["enabled"],
            "forward": _status_counts(conn, "forward_heads"),
            "blocked": conn.execute(
                "SELECT count(*) FROM forward_heads WHERE error IS NOT NULL"
            ).fetchone()[0],
            "automation": _status_counts(conn, "automation_runs"),
            "lab": _status_counts(conn, "lab_jobs"),
            "expired": conn.execute(
                "SELECT count(*) FROM lab_jobs WHERE lease_ms<?", (stamp,)
            ).fetchone()[0],
            "paper_errors": conn.execute(
                "SELECT count(*) FROM paper_progress WHERE error IS NOT NULL"
            ).fetchone()[0],
            "templates": _templates(conn),
        }


@router.post("/integrity")
def integrity():
    research = Path(db.DATABASE).resolve()
    checks = {}
    for label, path in [
        ("research", research),
        ("fixed", research.parent.parent / "database" / "trading.sqlite3"),
    ]:
        if (
            not path.is_file()
            or path.resolve() != path
            or (label == "fixed" and research.parent.name != "research")
        ):
            checks[label] = "UNAVAILABLE"
            continue
        from tradeforge.postgres import active, open_pg
        schema = "catalog" if label == "fixed" else "research"
        if active(path, schema):
            from tempfile import TemporaryDirectory
            from tradeforge.pg_snapshot import export_store
            try:
                with TemporaryDirectory() as directory, open_pg(schema,"reader") as pg, pg.transaction():
                    pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    export_store(pg, schema, Path(directory) / "verify.sqlite3")
                checks[label] = "OK"
            except Exception:
                log.exception("Could not verify PostgreSQL store %s", schema)
                checks[label] = "ERROR"
            continue
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("BEGIN")
                ok = conn.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",)
                fk = conn.execute("PRAGMA foreign_key_check").fetchone()
                checks[label] = "OK" if ok and not fk else "FAILED"
        except sqlite3.Error:
            checks[label] = "ERROR"
    return {"checked_ms": recorder.now_ms(), "catalogs": checks}


async def _periodic(stop, job, interval):
    failures = 0
    while not stop.is_set():
        try:
            await job()
            failures = 0
        except Exception:
            failures = min(6, failures + 1)
            log.exception("Operation %s failed", job.__name__)
        try:
            await asyncio.wait_for(stop.wait(), min(60, interval * 2**failures))
        except TimeoutError:
            pass


async def supervise(manager, stop):
    async def recover():
        job = await owned_thread(ops_policy.claim_recovery)
        if job:
            await manager.launch(*job, recovery=True)

    async def attach():
        await owned_thread(ops_policy.attach)

    async def backup():
        await owned_thread(ops_backup.run)

    await asyncio.gather(
        _periodic(stop, recover, 3),
        _periodic(stop, attach, 2),
        _periodic(stop, backup, 30),
    )
