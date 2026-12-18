"""One verified backup per UTC day for an opted-in standard local profile."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from scripts import forex_backup

from . import db, quote_recording
from .lab_worker import notify
from .ops_policy import identity, policy
from .recording_lease import expire

RETRY_MS = 300_000
STALE_MS = 3_600_000


def locations():
    data = Path(db.DATABASE).absolute()
    profile = data.parent.parent
    if data != profile / "research" / "tradeforge.sqlite3" or data.resolve() != data:
        raise ValueError("A standard, unlinked research database is required")
    if not (profile / "database" / "trading.sqlite3").is_file():
        raise ValueError("Fixed catalog missing in the standard profile")
    dest = profile.with_name(profile.name + "-backups")
    if dest.is_symlink() or dest.resolve() != dest:
        raise ValueError("Backup destination must be an independent directory")
    return profile, dest


def busy(conn):
    return any(
        conn.execute(sql).fetchone()
        for sql in (
            "SELECT 1 FROM quote_recordings WHERE state='RUNNING' LIMIT 1",
            "SELECT 1 FROM paper_progress WHERE status IN ('RUNNING','LIQUIDATING') LIMIT 1",
            "SELECT 1 FROM forward_heads WHERE status IN ('RUNNING','LIQUIDATING') LIMIT 1",
            "SELECT 1 FROM automation_runs WHERE status='RUNNING' LIMIT 1",
            "SELECT 1 FROM lab_jobs WHERE status='RUNNING' LIMIT 1",
        )
    )


def due(conn, stamp):
    cfg = policy(conn)
    if not cfg["backup_utc"]:
        return None
    moment = datetime.fromtimestamp(stamp / 1000, UTC)
    hour, minute = map(int, cfg["backup_utc"].split(":"))
    target = int(
        moment.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
        * 1000
    )
    if not cfg["saved_ms"] <= target <= stamp:
        return None
    day = moment.date()
    last = conn.execute(
        "SELECT * FROM ops_backups WHERE day=?", (day.isoformat(),)
    ).fetchone()
    if last:
        age = stamp - last["updated_ms"]
        if last["status"] == "VERIFIED" or (
            last["status"] == "FAILED" and (last["attempts"] >= 3 or age < RETRY_MS)
        ):
            return None
        if last["status"] == "RUNNING" and age < STALE_MS:
            return None
    return day, cfg["revision"]


def claim(lease=None):
    from .job_ownership import permits
    with db.transaction() as conn:
        if not due(conn, quote_recording.now_ms()):
            return None
        conn.execute("BEGIN IMMEDIATE")
        stamp = quote_recording.now_ms()
        pending = due(conn, stamp)
        if not pending or not permits(conn, "BACKUP", "LOCAL", lease):
            return None
        if lease and str(pending[0]) != lease["session"]:
            return None
        # An abandoned recorder cannot keep every subsequent backup waiting.
        expire(conn, stamp)
        if busy(conn):
            return None
        day, revision = pending
        # Preserve the ID of the daily snapshot across a lease takeover. The
        # attempt number fences a late worker from completing a newer claim.
        token = uuid4().hex
        conn.execute(
            """INSERT INTO ops_backups VALUES(?,?,'RUNNING',1,?,?,NULL,NULL)
          ON CONFLICT(day) DO UPDATE SET status='RUNNING',revision=excluded.revision,attempts=attempts+1,
          updated_ms=excluded.updated_ms,detail=NULL""",
            (day.isoformat(), revision, token, stamp),
        )
        row = conn.execute(
            "SELECT token,attempts FROM ops_backups WHERE day=?", (day.isoformat(),)
        ).fetchone()
        return day, tuple(row)


def capture(day, lease=None):
    job = db.one(
        "SELECT token FROM ops_backups WHERE day=? AND status='RUNNING'",
        (day.isoformat(),),
    )
    if not job:
        raise ValueError("Missing backup claim")
    source, parent = locations()
    target = parent / ("tf-daily-" + day.isoformat())
    if target.is_symlink() or target.resolve() != target:
        raise ValueError("Unexpected backup link")
    if not target.exists():
        @contextmanager
        def guard():
            from .job_ownership import permits
            with db.transaction() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if not permits(conn, "BACKUP", "LOCAL", lease):
                    raise ValueError("Managed backup claim expired before publication")
                yield

        forex_backup.create(source, parent, daily=day, **({"publication_guard": guard} if lease else {}))
    # A previous process may have published the directory and then died before
    # acknowledging it. Reconcile the original snapshot instead of overwriting it.
    manifest = forex_backup.verify(target)
    path = target / "research" / "tradeforge.sqlite3"
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as conn:
        if not conn.execute(
            """SELECT 1 FROM ops_backups b JOIN ops_policies p ON b.revision=p.revision
                WHERE b.day=? AND b.status='RUNNING' AND p.profile=? AND b.token=?""",
            (day.isoformat(), identity(), job["token"]),
        ).fetchone():
            raise ValueError("Snapshot belongs to another profile or date")
    return len(manifest["files"])


def run(lease=None):
    item = claim(lease)
    if not item:
        return False
    day, (token, attempt) = item
    try:
        files = capture(day, lease)
        status, detail = "VERIFIED", f"{files} verified files"
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        files, status, detail = None, "FAILED", str(exc)[:180]
    with db.transaction() as conn:
        if lease:
            from .job_ownership import permits
            conn.execute("BEGIN IMMEDIATE")
            if not permits(conn, "BACKUP", "LOCAL", lease):
                return False
        if conn.execute(
            """UPDATE ops_backups SET status=?,files=?,detail=?,updated_ms=?
                    WHERE day=? AND token=? AND attempts=? AND status='RUNNING'""",
            (
                status,
                files,
                detail,
                quote_recording.now_ms(),
                day.isoformat(),
                token,
                attempt,
            ),
        ).rowcount:
            notify(
                conn,
                "OPERATIONS",
                day.isoformat(),
                f"Backup {status} · {day} · {detail}",
            )
    return True
