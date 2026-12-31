"""Local recording history, synchronized playback, scheduling and cold archives."""

import asyncio
import json
import logging
import os
import re
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from tempfile import mkstemp
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .worker_lifecycle import acquire_or_release, owned_thread
from . import db
from . import quote_recording as rec
from .recording_engine import read_frame
from .recording_lease import snapshot

router = APIRouter(prefix="/api/market/engine")
log = logging.getLogger(__name__)
DAY = 86_400_000
_archive_guard = Lock()


@router.get("/sessions")
def sessions(before: int | None = Query(None, ge=1, le=2**63 - 1), archived: bool = False):
    with snapshot(rec.now_ms) as conn:
        rowid = "_tf_rowid" if getattr(conn, "pg", None) is not None else "rowid"
        archive_clause = "a.recording_id IS NOT NULL" if archived else "a.recording_id IS NULL"
        sql = f"""SELECT r.{rowid} AS cursor,r.id,r.state,r.symbols,r.started_ms,r.samples,r.feed_id,
            t.from_ms,t.cursor_ms,t.parent_id,a.sha256,a.bytes,a.archived_ms
            FROM quote_recordings r JOIN tick_runs t ON t.recording_id=r.id
            LEFT JOIN recording_archives a ON a.recording_id=r.id
            WHERE {archive_clause} AND r.{rowid} < ?
            ORDER BY r.{rowid} DESC LIMIT 31"""
        items = [dict(r) for r in conn.execute(sql, (before or 2**63 - 1,))]
    for item in items:
        item["symbols"] = json.loads(item["symbols"])
    return {"items": items[:30], "next_cursor": items[29]["cursor"] if len(items) > 30 else None}


@router.get("/sessions/{key}/frame")
def frame(
    key: str,
    timeframe: Literal["M1", "M2", "M3", "M5", "M10", "M15", "M30", "H1", "H4"] = "M1",
    side: Literal["bid", "ask"] = "bid",
    position: int | None = Query(None, ge=0, le=2_000_000),
    decision_id: str | None = Query(None, pattern="^[a-f0-9]{64}$"),
    alert_id: int | None = Query(None, ge=1, le=2**63 - 1),
):
    with snapshot(rec.now_ms) as conn:
        info = rec.read_detail(conn, key)
        if decision_id and alert_id is not None:
            raise HTTPException(422, "Choose one replay snapshot")
        if decision_id or alert_id is not None:
            pin = conn.execute("""SELECT attempt,position,end_ms FROM automation_decisions
                WHERE id=? AND recording_id=? AND feed_id=?""",
                (decision_id, key, info["feed_id"])).fetchone() if decision_id else conn.execute("""SELECT a.attempt,a.position,a.end_ms FROM recording_alerts a
                JOIN recording_watch_runs w ON a.run_id=w.id
                WHERE a.id=? AND w.recording_id=?""", (alert_id, key)).fetchone()
            if not pin:
                raise HTTPException(404, "Alert does not belong to this recording")
            if pin["position"] > info["samples"] or pin["end_ms"] > info["ticks"]["cursor_ms"]:
                raise HTTPException(409, "Alert source is incomplete")
            # Freeze both clocks. Empty reads can advance time at the same tick position.
            info = dict(info, source_total=info["samples"], samples=pin["position"], state="SNAPSHOT", reason=None,
                        recover_until_ms=None, recovered_by=None,
                        ticks=dict(info["ticks"], attempts=pin["attempt"], cursor_ms=pin["end_ms"], parent_id=None,
                                   retries=0, duplicates=None, recovered_windows=None, last_error=None))
        result = read_frame(conn, info, timeframe, side, position)
        if info["state"] == "RUNNING":
            monitor = conn.execute("""SELECT w.revision,w.state,w.evaluated,w.skipped,w.processed_ms,
                    a.id,a.direction,a.closed_ms,a.symbol,a.rule_index,v.rules
                FROM recording_watch_runs w JOIN recording_watches v USING(revision)
                LEFT JOIN recording_alerts a ON a.id=(SELECT id FROM recording_alerts
                    WHERE run_id=w.id ORDER BY closed_ms DESC,rule_index DESC,symbol DESC LIMIT 1)
                WHERE w.recording_id=? AND w.origin='CAPTURE'""", (key,)).fetchone()
            if monitor:
                item = dict(monitor)
                rules = json.loads(item.pop("rules"))
                item["rule_name"] = rules[item["rule_index"]]["name"] if item["id"] else None
                result["watch"] = item
        return result


_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _path(key):
    # Only safe recording IDs within the archive root are accepted as file names.
    if not isinstance(key, str) or not _KEY_PATTERN.fullmatch(key):
        raise HTTPException(400, "Invalid recording identifier")
    archive_root = (Path(db.DATABASE).parent / "tick-archives").resolve()
    resolved = (archive_root / (key + ".jsonl")).resolve()
    if not resolved.is_relative_to(archive_root):
        raise HTTPException(400, "Invalid recording identifier")
    return resolved


def _fsync_dir(directory):
    if os.name != "nt" and hasattr(os, "O_DIRECTORY"):
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def _verify_archive_identity(key, expected_sha256):
    source = checked_file({"recording_id": key, "sha256": expected_sha256})
    try:
        st = os.fstat(source.fileno())
        return (st.st_dev, st.st_ino, st.st_size)
    finally:
        source.close()


def _check_archive_unchanged(target, identity, expected_size):
    try:
        st = target.stat()
    except OSError as exc:
        raise HTTPException(409, "Recording archive unavailable") from exc
    if (st.st_dev, st.st_ino, st.st_size) != identity or st.st_size != expected_size:
        raise HTTPException(409, "Recording archive changed during registration")


def checked_file(row):
    try:
        source = _path(row["recording_id"]).open("rb")
    except OSError as exc:
        raise HTTPException(409, "Recording archive unavailable") from exc
    try:
        if file_digest(source, "sha256").hexdigest() != row["sha256"]:
            raise HTTPException(409, "Recording archive checksum mismatch")
        source.seek(0)
        return source
    except BaseException:
        source.close()
        raise


def _archive(key, lease=None):
    info = rec.detail(key)
    if "ticks" not in info or info["state"] == "RUNNING":
        raise HTTPException(409, "Select a finished tick recording")
    old = db.one("SELECT * FROM recording_archives WHERE recording_id=?", (key,))
    if old:
        checked_file(old).close()
        return old
    # An archive must never certify a truncated or discontinuous source.
    counts = db.one(
        """SELECT COUNT(*) AS n, COALESCE(MAX(sequence),0) AS last,
        COALESCE(MIN(sequence),1) AS first FROM recorded_ticks WHERE recording_id=?""",
        (key,),
    )
    if counts["first"] != 1 or counts["n"] != info["samples"] or counts["last"] != info["samples"]:
        raise HTTPException(409, "Recording sequence incomplete")
    target = _path(info["id"])
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = mkstemp(dir=target.parent, suffix=".part")
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            for page in rec.export_lines(info):
                out.write(page.encode("utf8"))
            out.flush()
            os.fsync(out.fileno())
        with temp.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        size = temp.stat().st_size
        # Verify any existing archive outside BEGIN IMMEDIATE so SHA-256 work
        # never stalls database writers.
        existing_identity = _verify_archive_identity(key, digest) if target.exists() else None
        # Publication never replaces an existing artifact. A retry after a
        # crash can finish registering the already published identical file.
        recheck_needed = False
        with db.transaction() as conn:
            if lease:
                from .job_ownership import permits
                conn.execute("BEGIN IMMEDIATE")
                if not permits(conn, "RETENTION", "FX", lease):
                    raise HTTPException(409, "Retention claim expired before publication")
            if existing_identity is None:
                try:
                    os.link(temp, target)
                    _fsync_dir(target.parent)
                except FileExistsError:
                    recheck_needed = True
            else:
                _check_archive_unchanged(target, existing_identity, size)
            if recheck_needed:
                # Lost a concurrent link race; drop the write lock before hashing.
                conn.rollback()
            else:
                if lease and not permits(conn, "RETENTION", "FX", lease):
                    raise HTTPException(409, "Retention claim expired before registration")
                conn.execute(
                    """INSERT INTO recording_archives VALUES(?,?,?,?)
                    ON CONFLICT(recording_id) DO NOTHING""",
                    (key, digest, size, rec.now_ms()),
                )
        if recheck_needed:
            existing_identity = _verify_archive_identity(key, digest)
            with db.transaction() as conn:
                if lease:
                    from .job_ownership import permits
                    conn.execute("BEGIN IMMEDIATE")
                    if not permits(conn, "RETENTION", "FX", lease):
                        raise HTTPException(409, "Retention claim expired before registration")
                _check_archive_unchanged(target, existing_identity, size)
                if lease and not permits(conn, "RETENTION", "FX", lease):
                    raise HTTPException(409, "Retention claim expired before registration")
                conn.execute(
                    """INSERT INTO recording_archives VALUES(?,?,?,?)
                    ON CONFLICT(recording_id) DO NOTHING""",
                    (key, digest, size, rec.now_ms()),
                )
        return db.one("SELECT * FROM recording_archives WHERE recording_id=?", (key,))
    finally:
        temp.unlink(missing_ok=True)


@router.post("/sessions/{key}/archive")
def archive(key: str):
    return _guarded_archive(key)


def _guarded_archive(key, lease=None):
    if not _archive_guard.acquire(blocking=False):
        raise HTTPException(409, "Another archive is being written")
    try:
        return _archive(key, lease)
    except OSError as exc:
        raise HTTPException(503, "Cannot write archive. Check storage and filesystem support.") from exc
    finally:
        _archive_guard.release()


@router.get("/sessions/{key}/archive")
def download_archive(key: str):
    row = db.one("SELECT * FROM recording_archives WHERE recording_id=?", (key,))
    if not row:
        raise HTTPException(404, "Archive unavailable")
    source = checked_file(row)

    def chunks():
        with source:
            while block := source.read(256 * 1024):
                yield block

    return StreamingResponse(
        chunks(),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="ticks-{key}.jsonl"',
            "ETag": '"' + row["sha256"] + '"',
        },
    )


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = False
    utc: str = Field(default="07:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    weekdays_only: bool = True
    recording: rec.RecordingConfig = Field(
        default_factory=lambda: rec.RecordingConfig(symbols=["EURUSD", "GBPUSD"], mode="TICKS")
    )
    archive_after_days: int = Field(default=0, ge=0, le=3650)


class ScheduleUpdate(Schedule):
    revision: int = Field(ge=0, le=2**63 - 2)


def _settings(row):
    return Schedule.model_validate_json(row["settings"]) if row else Schedule()


@router.get("/schedule")
def schedule():
    row = db.one("SELECT * FROM recording_schedule WHERE id=1")
    last = db.one("""SELECT o.*,r.state,r.reason FROM recording_occurrences o LEFT JOIN quote_recordings r
        ON r.id=o.recording_id ORDER BY due_ms DESC LIMIT 1""")
    return dict(**_settings(row).model_dump(), revision=row["revision"] if row else 0, last=last)


@router.post("/schedule")
def save_schedule(update: ScheduleUpdate):
    if update.recording.mode != "TICKS":
        raise HTTPException(422, "Only tick recordings can be scheduled")
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT revision FROM recording_schedule WHERE id=1").fetchone()
        if (row[0] if row else 0) != update.revision:
            raise HTTPException(409, "Schedule changed. Reopen settings before saving.")
        conn.execute(
            """INSERT INTO recording_schedule VALUES(1,?,?,?) ON CONFLICT(id)
            DO UPDATE SET settings=excluded.settings,revision=excluded.revision,saved_ms=excluded.saved_ms""",
            (update.model_dump_json(exclude={"revision"}), update.revision + 1, rec.now_ms()),
        )
    return schedule()


def _due(row, now):
    if not row:
        return None
    cfg = _settings(row)
    if not cfg.enabled or (cfg.weekdays_only and datetime.fromtimestamp(now / 1000, UTC).weekday() >= 5):
        return None
    h, m = map(int, cfg.utc.split(":"))
    due = now // DAY * DAY + (h * 60 + m) * 60_000
    if row["saved_ms"] <= now and due <= now < due + 60_000:
        return due
    return None


def claim_due():
    from .job_ownership import legacy
    row = db.one("SELECT * FROM recording_schedule WHERE id=1")
    due = _due(row, rec.now_ms())
    if due is None or db.one("SELECT 1 FROM recording_occurrences WHERE due_ms=?", (due,)):
        return None
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM recording_schedule WHERE id=1").fetchone()
        now = rec.now_ms()
        if (
            _due(current, now) != due or not legacy(conn, "RECORD", "FX")
            or conn.execute("SELECT 1 FROM recording_occurrences WHERE due_ms=?", (due,)).fetchone()
        ):
            return None
        config = _settings(current).recording
        try:
            key = rec.claim_locked(conn, config, None, now)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            key = None
        conn.execute(
            "INSERT INTO recording_occurrences VALUES(?,?,?,?)",
            (due, current["revision"], "STARTED" if key else "BUSY", key),
        )
        return (key, config) if key else None


def retention_candidate(conn, days, stamp):
    return conn.execute(
        """SELECT r.id,r.ended_ms FROM quote_recordings r JOIN tick_runs t ON t.recording_id=r.id
        WHERE r.ended_ms<=? AND r.state!='RUNNING' AND NOT EXISTS
        (SELECT 1 FROM recording_archives a WHERE a.recording_id=r.id)
        ORDER BY r.ended_ms,r.id LIMIT 1""",
        (stamp - days * DAY,),
    ).fetchone()


def archive_due(lease=None):
    from .job_ownership import handoff, permits
    with handoff("RETENTION"):
        with db.transaction() as conn:
            conn.execute("BEGIN")
            days = _settings(conn.execute("SELECT * FROM recording_schedule WHERE id=1").fetchone()).archive_after_days
            if not days or not permits(conn, "RETENTION", "FX", lease):
                return False
            candidate = retention_candidate(conn, days, rec.now_ms())
        if candidate and (not lease or candidate[0] == lease["session"]):
            _guarded_archive(candidate[0], lease)
            return True
        return False


async def supervise(manager, stop):
    # A large export must not prevent the next UTC start or delay cancellation
    # of the active terminal worker during API shutdown.
    await asyncio.gather(_schedule_loop(manager, stop), _retention_loop(stop))


async def _schedule_loop(manager, stop):
    while not stop.is_set():
        try:
            job = await acquire_or_release(
                asyncio.to_thread(claim_due),
                lambda job: owned_thread(rec.finish, job[0], "INTERRUPTED", "SHUTDOWN"),
            )
            if job:
                await manager.launch(*job)
        except Exception:
            log.exception("Recording schedule check failed")
        try:
            await asyncio.wait_for(stop.wait(), 5)
        except TimeoutError:
            pass


async def _retention_loop(stop):
    while not stop.is_set():
        try:
            await owned_thread(archive_due)
        except Exception:
            log.exception("Automatic recording archive failed")
        try:
            await asyncio.wait_for(stop.wait(), 60)
        except TimeoutError:
            pass
