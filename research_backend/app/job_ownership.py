"""Explicit handoff of existing jobs. Managed workers can only run local research."""
import asyncio
import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field

from tradeforge import supervisor_lock
from . import db, ops_backup, ops_policy, quote_recording, recording_hub, venue_clock
from .markets import automation
from .markets.contracts import Input, canonical, check, digest

log = logging.getLogger(__name__)
JOBS = {
    ("BACKUP", "LOCAL"): ("Verified backup schedule", "Same UTC day only"),
    ("RETENTION", "FX"): ("Recording retention", "Oldest eligible finished tick recording first"),
    ("RECORD", "FX"): ("Scheduled tick recording", "Never replay a missed live start"),
    ("RECOVERY", "FX"): ("Tick recovery", "Only within the original bounded recovery window"),
    ("PAPER_START", "FX"): ("Scheduled paper start", "Fresh first poll within 90 seconds only"),
    ("ROUTINE", "NSE"): ("NSE research routine", "Opening windows expire. Local review until midnight IST"),
    ("ROUTINE", "BSE"): ("BSE research routine", "Opening windows expire. Local review until midnight IST"),
    ("MIDNIGHT", "FX"): ("Midnight research", "Latest completed New York weekday at 05:05. Local quality summary only"),
}
INTERACTIVE = {"RECORD", "RECOVERY", "PAPER_START"}
LEASE_MS = 300_000
DONE_PREFIX = "supervisor/done/"
DONE_RETENTION_MS = 90 * 86_400_000


class Transfer(Input):
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    job: str
    venue: str
    owner: Literal["LEGACY", "MANAGED"]


def now_ms():
    return quote_recording.now_ms()


def _storage():
    return Path(db.DATABASE).resolve().parent.parent


def _ready():
    return supervisor_lock.managed() and supervisor_lock.worker_allowed(_storage())


def _get(conn, key):
    row = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _put(conn, key, data):
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (key, canonical(data)))


def _key(job, venue):
    return f"supervisor/v1/{job}/{venue}"


def _owner(conn, job, venue):
    return _get(conn, _key(job, venue)) or {"owner": "LEGACY"}


def legacy(conn, job, venue):
    """Check in the same writer transaction as a legacy claim."""
    return not supervisor_lock.managed() and _owner(conn, job, venue)["owner"] == "LEGACY"


@contextmanager
def handoff(job):
    # External CLI and retention have their own publication paths outside SQL.
    # Hold the same OS lock as ownership changes throughout those operations.
    if job in ("MIDNIGHT", "RETENTION"):
        with supervisor_lock.exclusive(Path(db.DATABASE).resolve().parent, job.lower()):
            yield
    else:
        yield


def _source(conn, job, venue):
    if job == "ROUTINE":
        raw = _get(conn, "schedule/" + venue) or dict(venue=venue, enabled=False)
        spec = automation.Schedule.model_validate(raw)
        external = spec.refresh_external or spec.coach
        return spec.enabled, raw, "Disable external refresh and coaching first" if external else ""
    if job == "MIDNIGHT":
        return True, {"mode": "local-quality-v1"}, ""
    if job in ("RECORD", "RETENTION"):
        row = conn.execute("SELECT * FROM recording_schedule WHERE id=1").fetchone()
        cfg = recording_hub._settings(row)
        if job == "RETENTION":
            return bool(cfg.archive_after_days), cfg.archive_after_days, ""
        return cfg.enabled, cfg.model_dump(), "Interactive MT5 required"
    cfg = ops_policy.policy(conn)
    if job == "BACKUP":
        try:
            ops_backup.locations()
        except (ValueError, OSError):
            return bool(cfg["backup_utc"]), cfg, "Standard backup profile unavailable"
        return bool(cfg["backup_utc"]), cfg, ""
    if job == "PAPER_START":
        return bool(cfg["template"]), cfg, "Requires an interactive scheduled recording"
    return cfg["recovery"], cfg, "Interactive MT5 required"


def _slot(conn, job, venue, source, now):
    """Return display state, next boundary and an internal dispatch identity when due."""
    stamp = venue_clock.millis(now)
    if job in INTERACTIVE:
        market = venue_clock.market(conn, venue, now)
        return "UNSUPPORTED", market["next_ms"], None
    if job == "MIDNIGHT":
        day, due, following = venue_clock.midnight(now)
        return "DUE", following, (day, "SUMMARY", due)
    if job == "BACKUP":
        clock = time.fromisoformat(source["backup_utc"])
        target = venue_clock.millis(datetime.combine(now.date(), clock, UTC))
        if target > stamp:
            return "WAITING", target, None
        if source["saved_ms"] > target:
            return "WAITING", target + 86_400_000, None
        row = conn.execute("SELECT status,updated_ms,attempts FROM ops_backups WHERE day=?",
                           (str(now.date()),)).fetchone()
        if row:
            if row[0] == "VERIFIED":
                return "DONE", target + 86_400_000, None
            if row[0] == "FAILED" and row[2] >= 3:
                return "FAILED", target + 86_400_000, None
            until = row[1] + (ops_backup.STALE_MS if row[0] == "RUNNING" else ops_backup.RETRY_MS)
            if until > stamp:
                return "WAITING", until, None
        return "DUE", stamp, (str(now.date()), "VERIFY", target)
    if job == "RETENTION":
        row = recording_hub.retention_candidate(conn, source, stamp)
        return ("DUE", stamp, (row[0], "ARCHIVE", row[1])) if row else ("WAITING", None, None)
    rule, phases = venue_clock.india(conn, automation.Schedule.model_validate(source), now)
    if not rule or rule.closed:
        market = venue_clock.market(conn, venue, now)
        return market["state"], market["next_ms"], None
    for phase, start, end in phases:
        if stamp < start:
            return "WAITING", start, None
        if stamp < end:
            row = conn.execute("SELECT receipt,expires,attempts FROM routine_claim WHERE venue=? AND day=? AND phase=?",
                               (venue, rule.day, phase)).fetchone()
            if row:
                if row[0]:
                    continue
                if row[1] > stamp:
                    return "WAITING", row[1], None
                if row[2] >= 3:
                    return "FAILED", end, None
            return "DUE", stamp, (rule.day, phase, start)
    return "WAITING", None, None


def _row(conn, job, venue, now):
    enabled, source, blocked = _source(conn, job, venue)
    owner = _owner(conn, job, venue)
    lease = _get(conn, _key(job, venue) + "/lease")
    version = digest([ops_policy.identity(), job, venue, source])
    managed = owner["owner"] == "MANAGED"
    label, catch_up = JOBS[job, venue]
    due, slot = None, None
    stamp = venue_clock.millis(now)
    if managed and owner["version"] != version:
        state, reason = "PAUSED", "Profile or settings changed. Return to legacy and review"
    elif not enabled:
        state, reason = "DISABLED", "Configure this job before transfer"
    elif blocked:
        state, reason = "UNSUPPORTED", blocked
    elif managed and not _ready():
        state, reason = "PAUSED", "Waiting for the managed service and fresh health"
    elif job == "MIDNIGHT" and not managed:
        state, reason = "EXTERNAL", "External task status unknown. Transfer replaces capture with local review"
    else:
        state, due, slot = _slot(conn, job, venue, source, now)
        reason = {"UNKNOWN": "Unverified exchange hours", "CLOSED": "Exchange closed",
                  "DUE": "Eligible now", "DONE": "Session completed", "FAILED": "Retry limit reached",
                  "WAITING": "Waiting for an eligible window"}[state]
    active = bool(lease and lease["state"] == "RUNNING" and lease["until"] > stamp)
    if active and state != "PAUSED":
        state, due, reason = "RUNNING", lease["until"], "Local job claimed"
    elif slot:
        # A transfer or an edit cannot make an already completed occurrence run again.
        occurrence = digest([ops_policy.identity(), job, venue, *slot[:2]])
        if _get(conn, "supervisor/done/" + occurrence):
            state, reason = "DONE", "Session completed"
        elif lease and lease["occurrence"] == occurrence and lease["state"] in ("FAILED", "WAITING"):
            if lease["attempt"] >= 3 and job != "BACKUP":
                state, due, reason = "FAILED", None, "Retry limit reached"
            elif lease["until"] > stamp:
                state, due, reason = "WAITING", lease["until"], "Retry scheduled"
    row = dict(job=job, venue=venue, label=label, catch_up=catch_up, owner=owner["owner"],
               enabled=enabled and (job != "MIDNIGHT" or managed), next_ms=due,
               transferable=not active and (managed or (enabled and not blocked)),
               state=state, reason=reason, last=lease["last"] if lease else None)
    return row, version, slot, source


def _preview(conn):
    now = datetime.fromtimestamp(now_ms()/1000, UTC)
    jobs, inputs = [], []
    for job, venue in JOBS:
        row, version, _, _ = _row(conn, job, venue, now)
        jobs.append(row)
        inputs.append([version, _owner(conn, job, venue)])
    return dict(revision=digest(inputs), jobs=jobs, managed=supervisor_lock.managed())


def preview():
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _preview(conn)


def _receipt(conn, kind, payload):
    key = digest([kind, payload])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (key, kind, now_ms(), canonical(payload)))
    return key


def transfer(change: Transfer):
    check(not supervisor_lock.managed(), "Change ownership in the manual API", 409)
    job, venue = change.job, change.venue
    check((job, venue) in JOBS, "Unknown job")
    try:
        with handoff(job), db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = _preview(conn)
            check(current["revision"] == change.revision, "Schedule changed. Reload jobs", 409)
            row, version, _, _ = _row(conn, job, venue, datetime.fromtimestamp(now_ms()/1000, UTC))
            check(row["owner"] != change.owner and row["transferable"], "Job is unavailable or busy", 409)
            if job == "BACKUP":
                check(not conn.execute("SELECT 1 FROM ops_backups WHERE status='RUNNING' AND updated_ms>?",
                                       (now_ms()-ops_backup.STALE_MS,)).fetchone(), "Backup in progress", 409)
            if job == "ROUTINE":
                check(not conn.execute("SELECT 1 FROM routine_claim WHERE venue=? AND receipt IS NULL AND expires>?",
                                       (venue, now_ms())).fetchone(), "Routine in progress", 409)
            record = dict(job=job, venue=venue, owner=change.owner, version=version, at_ms=now_ms(),
                          previous=change.revision)
            record["receipt"] = _receipt(conn, "JOB_HANDOFF", record)
            _put(conn, _key(job, venue), record)
    except supervisor_lock.Busy:
        check(False, "A legacy job is still active", 409)
    return preview()


def _claim(job, venue):
    if not _ready() or job in INTERACTIVE:
        return None
    with db.transaction() as conn:
        if _owner(conn, job, venue)["owner"] != "MANAGED":
            return None
        conn.execute("BEGIN IMMEDIATE")
        stamp = now_ms()
        row, version, slot, source = _row(conn, job, venue, datetime.fromtimestamp(stamp/1000, UTC))
        if row["owner"] != "MANAGED" or not _ready():
            return None
        key = _key(job, venue) + "/lease"
        old = _get(conn, key)
        if (old and old["state"] == "RUNNING" and old["until"] <= stamp
                and old["version"] == version and _published(conn, old)):
            # The domain operation committed but the process died before scheduler acknowledgement.
            _complete(conn, old, True, "Existing domain receipt", stamp)
            return None
        if row["state"] != "DUE":
            return None
        occurrence = digest([ops_policy.identity(), job, venue, *slot[:2]])
        attempt = 1
        if old and old["occurrence"] == occurrence:
            attempt += old["attempt"]
        lease = dict(job=job, venue=venue, phase=slot[1], session=slot[0], occurrence=occurrence,
                     version=version, token=uuid4().hex, state="RUNNING", attempt=attempt,
                     until=stamp+(ops_backup.STALE_MS if job == "BACKUP" else LEASE_MS),
                     last=dict(at_ms=stamp, state="RUNNING", reason="Claimed local work"))
        _put(conn, key, lease)
        return lease, source


def _published(conn, lease):
    session = lease["session"]
    if lease["job"] == "BACKUP":
        return conn.execute("SELECT 1 FROM ops_backups WHERE day=? AND status='VERIFIED'",
                            (session,)).fetchone()
    if lease["job"] == "RETENTION":
        return conn.execute("SELECT 1 FROM recording_archives WHERE recording_id=?", (session,)).fetchone()
    if lease["job"] == "ROUTINE":
        return conn.execute("""SELECT 1 FROM routine_claim r JOIN desk_report d ON d.id=r.receipt
            WHERE r.venue=? AND r.day=? AND r.phase=?""",
            (lease["venue"], session, lease["phase"])).fetchone()
    return None


def permits(conn, job, venue, lease=None):
    """Fence stale workers by profile, source revision, live parent and claim token."""
    if lease is None:
        return legacy(conn, job, venue)
    if not _ready() or lease["job"] != job or lease["venue"] != venue:
        return False
    owner = _owner(conn, job, venue)
    current = _get(conn, _key(job, venue) + "/lease")
    return (owner["owner"] == "MANAGED" and current == lease and lease["state"] == "RUNNING"
            and lease["last"]["at_ms"] <= now_ms() < lease["until"]
            and owner["version"] == lease["version"] == digest(
                [ops_policy.identity(), job, venue, _source(conn, job, venue)[1]]))


def _finish(lease, success, evidence=None):
    job, venue = lease["job"], lease["venue"]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not permits(conn, job, venue, lease):
            return False
        stamp = now_ms()
        if success is None:
            # A busy profile has not attempted a backup. Retry without consuming an attempt.
            _put(conn, _key(job, venue) + "/lease", dict(
                lease, state="WAITING", attempt=lease["attempt"]-1, until=stamp + 30_000,
                last=dict(at_ms=stamp, state="WAITING", reason="Waiting for a quiet profile")))
            return False
        _complete(conn, lease, success, evidence, stamp)
        return success


def _complete(conn, lease, success, evidence, stamp):
    state = "DONE" if success else "FAILED"
    reason = "Local work completed" if success else "Local work failed or deferred"
    result = dict(lease, state=state, until=stamp + (0 if success else 60_000),
                  last=dict(at_ms=stamp, state=state, reason=reason))
    key = _receipt(conn, "JOB_RESULT", dict(result, evidence=evidence))
    _put(conn, _key(lease["job"], lease["venue"]) + "/lease", result)
    if success:
        _put(conn, "supervisor/done/" + lease["occurrence"], key)


def _summary(lease):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        # Inspect only the stored session. No downloads, paper synchronization or order generation.
        return {quality: conn.execute(
            "SELECT count(*) FROM midnight_quality_windows WHERE day=? AND outcome=?",
            (lease["session"], quality)).fetchone()[0] for quality in ("clean", "stale", "wide")}


def _refund(lease):
    """Release a claimed lease and refund its attempt after a clean pre-start abort."""
    job, venue = lease["job"], lease["venue"]
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        owner = _owner(conn, job, venue)
        if owner["owner"] != "MANAGED" or owner.get("version") != lease["version"]:
            return False
        key = _key(job, venue) + "/lease"
        current = _get(conn, key)
        if current != lease or lease["state"] != "RUNNING":
            return False
        stamp = now_ms()
        _put(conn, key, dict(
            lease, state="WAITING", attempt=max(0, lease["attempt"] - 1), until=stamp,
            last=dict(at_ms=stamp, state="WAITING", reason="Pre-start abort; attempt refunded")))
        return True


def prune_done(conn, *, max_age_ms=DONE_RETENTION_MS, now=None, limit=128, after_key=None, max_pages=64):
    """Delete expired supervisor/done/* markers across the keyspace without prefix starvation.

    MIDNIGHT markers have no separate domain-table backstop in _row() and are never pruned.
    """
    if after_key is not None and not (isinstance(after_key, str) and after_key.startswith(DONE_PREFIX)):
        raise ValueError(f"after_key must start with {DONE_PREFIX}")
    if max_age_ms <= 0 or limit <= 0 or max_pages <= 0:
        return 0
    cutoff = (now_ms() if now is None else now) - max_age_ms
    upper = DONE_PREFIX + "~"
    cursor = DONE_PREFIX if after_key is None else after_key
    removed = 0
    for _ in range(max_pages):
        if cursor == DONE_PREFIX:
            rows = conn.execute(
                """SELECT key,payload FROM desk_policy WHERE key >= ? AND key <= ?
                   ORDER BY key LIMIT ?""",
                (DONE_PREFIX, upper, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT key,payload FROM desk_policy WHERE key >= ? AND key > ? AND key <= ?
                   ORDER BY key LIMIT ?""",
                (DONE_PREFIX, cursor, upper, limit),
            ).fetchall()
        if not rows:
            break
        cursor = rows[-1][0]
        for key, raw in rows:
            try:
                receipt_id = json.loads(raw)
            except (ValueError, TypeError, RecursionError):
                continue
            if not isinstance(receipt_id, str):
                continue
            report = conn.execute(
                "SELECT created,payload FROM desk_report WHERE id=? AND kind='JOB_RESULT'",
                (receipt_id,),
            ).fetchone()
            if report is None or report[0] >= cutoff:
                continue
            try:
                meta = json.loads(report[1])
            except (ValueError, TypeError, RecursionError):
                continue
            if not isinstance(meta, dict) or meta.get("job") == "MIDNIGHT":
                continue
            conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
            removed += 1
        if len(rows) < limit:
            break
    return removed


async def poll(job, venue):
    """Run at most one eligible local occurrence. Domain claims remain authoritative."""
    claimed = await asyncio.to_thread(_claim, job, venue)
    if not claimed:
        return False
    lease, source = claimed
    evidence, success = None, False
    if not _ready():
        await asyncio.to_thread(_refund, lease)
        return False
    try:
        if job == "BACKUP":
            attempted = await asyncio.to_thread(ops_backup.run, lease)
            row = await asyncio.to_thread(db.one, "SELECT status FROM ops_backups WHERE day=?",
                                          (lease["session"],))
            success = bool(row and row["status"] == "VERIFIED") if attempted else None
        elif job == "RETENTION":
            success = await asyncio.to_thread(recording_hub.archive_due, lease)
        elif job == "ROUTINE":
            result = await automation.collect(automation.Schedule.model_validate(source),
                                              lease["session"], lease["phase"], lease)
            success = bool(result)
            evidence = result and result["id"]
        elif job == "MIDNIGHT":
            evidence = await asyncio.to_thread(_summary, lease)
            success = True
    except Exception:
        log.warning("Managed job unavailable for %s/%s", job, venue)
    return await asyncio.to_thread(_finish, lease, success, evidence)


async def supervise(stop: asyncio.Event):
    async def worker(job, venue):
        while not stop.is_set():
            try:
                if _ready():
                    await poll(job, venue)
            except Exception:
                log.warning("Managed checks unavailable for %s/%s", job, venue)
            try:
                await asyncio.wait_for(stop.wait(), timeout=15)
            except TimeoutError:
                pass

    await asyncio.gather(*(worker(job, venue) for job, venue in JOBS if job not in INTERACTIVE))
