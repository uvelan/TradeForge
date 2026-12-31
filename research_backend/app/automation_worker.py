"""Independent simulation worker. One durable step per sealed UTC minute."""

import asyncio
import json
import logging
from bisect import bisect_left
from time import monotonic, time_ns

from .worker_lifecycle import owned_thread
from . import db
from .analysis_evidence import ResourceLimit, canonical
from .automation_source import (
    POLICY,
    SOURCE,
    binding,
    evaluate,
    requirements,
    validate,
    warmup_minutes,
)
from .recording_engine import FRAMES, MINUTE, _scan
from .recording_watch import _boundaries
from .strategy_evaluation_budget import deadline
from .strategy_evidence import fingerprint
from .tick_history import OVERLAP_MS

log = logging.getLogger(__name__)
BATCH = 6
MAX_TRACE = 256 * 1024


def now_ms():
    return time_ns() // 1_000_000


def enqueue(conn, key, version, feed, london, origin, start, revision=None):
    now = now_ms()
    conn.execute(
        """INSERT INTO automation_runs
        (recording_id,version_id,feed_id,london,origin,policy,revision,status,processed_ms,created_ms,updated_ms)
        VALUES(?,?,?,?,?,?,?,'RUNNING',?,?,?)
        ON CONFLICT(recording_id,version_id,london,origin,policy) DO UPDATE SET duplicate_starts=duplicate_starts+1""",
        (key, version, feed, london, origin, POLICY, revision, start, now, now),
    )
    row = conn.execute(
        """SELECT * FROM automation_runs WHERE recording_id=? AND version_id=?
        AND london=? AND origin=? AND policy=?""",
        (key, version, london, origin, POLICY),
    ).fetchone()
    if row["feed_id"] != feed:
        raise ValueError("Pinned recording feed changed")
    return dict(row)


def subscribe(conn, key, symbols, start):
    """The capture transaction only reads the latest policy and pins a job."""
    cfg = conn.execute("SELECT * FROM automation_policies ORDER BY revision DESC LIMIT 1").fetchone()
    if not cfg or not cfg["enabled"] or cfg["policy"] != POLICY:
        return
    latest = conn.execute(
        """SELECT status FROM strategy_versions WHERE strategy_id=
        (SELECT strategy_id FROM strategy_versions WHERE version_id=?) ORDER BY version DESC LIMIT 1""",
        (cfg["version_id"],),
    ).fetchone()
    if latest and latest[0] != "ARCHIVED" and set(json.loads(cfg["symbols"])).issubset(symbols):
        enqueue(
            conn, key, cfg["version_id"], cfg["feed_id"], cfg["london"], "MONITOR", start, cfg["revision"]
        )


def pending():
    return db.one(
        """SELECT a.id,a.generation FROM automation_runs a
        JOIN tick_runs t ON t.recording_id=a.recording_id JOIN quote_recordings r ON r.id=t.recording_id
        WHERE a.status='RUNNING' AND (r.state!='RUNNING' OR
            (r.feed_id IS NOT NULL AND r.feed_id!=a.feed_id) OR
            t.cursor_ms-? >= (a.processed_ms/?+1)*?)
        ORDER BY a.updated_ms,a.id LIMIT 1""",
        (OVERLAP_MS, MINUTE, MINUTE),
    )


def fail(run, reason, status="ERROR"):
    with db.transaction() as conn:
        conn.execute(
            """UPDATE automation_runs SET status=?,reason=?,generation=generation+1,updated_ms=?
            WHERE id=? AND generation=? AND status='RUNNING'""",
            (status, reason[:240], now_ms(), run["id"], run["generation"]),
        )


def _prepare(conn, job):
    row = conn.execute(
        """SELECT a.*,s.definition,s.configuration_fingerprint AS fingerprint,
        s.status AS version_state,t.from_ms,t.until_ms,t.cursor_ms,r.samples,r.feed_id AS actual_feed,
        r.state AS recording_state,r.symbols FROM automation_runs a
        JOIN strategy_versions s ON s.version_id=a.version_id JOIN tick_runs t USING(recording_id)
        JOIN quote_recordings r ON r.id=t.recording_id
        WHERE a.id=? AND a.generation=? AND a.status='RUNNING'""",
        (job["id"], job["generation"]),
    ).fetchone()
    if not row:
        return
    run = dict(row)
    if run["policy"] != POLICY or run["actual_feed"] != run["feed_id"]:
        raise ValueError("Feed unavailable or different from the pinned feed, or unsupported policy")
    definition = validate(
        {
            "definition": json.loads(run["definition"]),
            "status": run["version_state"],
            "configuration_fingerprint": run["fingerprint"],
        },
        run["london"],
    )
    keys = requirements(definition, run["london"])
    symbols = sorted({binding(definition, role).symbol for role, _ in keys})
    if not set(symbols).issubset(json.loads(run["symbols"])):
        raise ValueError("Missing required recording symbol")
    prev = run["processed_ms"]
    sealed = (run["cursor_ms"] - OVERLAP_MS) // MINUTE * MINUTE
    stop = max(prev, min(sealed, (prev // MINUTE + BATCH) * MINUTE))
    done = run["recording_state"] != "RUNNING" and stop >= sealed
    if stop == prev and not done:
        return
    ends, windows = _boundaries(conn, run, stop) if stop > prev else ([], [])
    minutes = {symbol: {} for symbol in symbols}
    # Retain full continuous minute history for this run rather than truncating by
    # warmup_minutes(): market structure, recursive indicator state, rearm_at, and
    # london_setup depend on every contiguous bar since (gap or from_ms), and the
    # compare scan enforces exact prefix parity.
    for bar in conn.execute("SELECT * FROM automation_minutes WHERE run_id=?", (run["id"],)):
        minutes[bar["symbol"]][bar["minute"]] = json.loads(bar["payload"])
    inserts = []
    if windows:
        # Read each sealed interval once from the immutable sequence, independently of UI rollups.
        for symbol in symbols:
            bars = _scan(conn, run["recording_id"], symbol, prev, stop, windows[-1][1])
            minutes[symbol].update(bars)
            inserts.extend((run["id"], symbol, minute, canonical(bar)) for minute, bar in bars.items())
    return run, definition, minutes, inserts, ends, windows, stop, done, max(FRAMES[f] for _, f in keys)


def _compute(run, definition, minutes, ends, windows, stop, stride):
    gap, after = run["last_gap"], run["rearm_at"]
    span = stride * MINUTE
    warmup = warmup_minutes(definition) * MINUTE
    decisions = []
    for close in range((run["processed_ms"] // MINUTE + 1) * MINUTE, stop + 1, MINUTE):
        started = monotonic()
        attempt, position, end, committed = windows[bisect_left(ends, close + OVERLAP_MS)]
        minute = close // MINUTE - 1
        missing = [symbol for symbol, lane in minutes.items() if minute not in lane]
        if missing or close - MINUTE < run["from_ms"]:
            gap, after = close, None
        start = ((gap or run["from_ms"]) + span - 1) // span * span
        first = start + ((warmup + span - 1) // span) * span
        if close <= start or close < first:
            reason = (
                "Missing complete M1 for " + ", ".join(missing)
                if missing
                else "Clipped start"
                if close - MINUTE < run["from_ms"]
                else "Waiting for continuous history"
            )
            trace = {"state": "INSUFFICIENT_EVIDENCE", "reason": reason, "first_eligible_ms": first}
        else:
            try:
                trace = evaluate(
                    definition, run, minutes, start // 1000, first // 1000, close // 1000, deadline(), after
                )
                if trace["terminal"]:
                    after = close // 1000
            except ResourceLimit:
                raise
            except ValueError as exc:
                trace = {"state": "BLOCKED", "reason": str(exc)[:240]}
                gap, after = close, None
        trace.update(
            recording_id=run["recording_id"],
            feed_id=run["feed_id"],
            version_id=run["version_id"],
            fingerprint=run["fingerprint"],
            source=SOURCE,
            policy=POLICY,
            london_enabled=bool(run["london"]),
            closed_ms=close,
            end_ms=end,
            position=position,
            attempt=attempt,
            committed_ms=committed,
            simulation=True,
            coverage_verified=False,
        )
        payload = canonical(trace)
        if len(payload.encode()) > MAX_TRACE:
            raise ResourceLimit("Recording decision exceeds the audit size limit")
        decisions.append(
            (
                fingerprint(trace),
                close,
                attempt,
                position,
                end,
                committed,
                trace["state"],
                trace["reason"],
                payload,
                int((monotonic() - started) * 1000),
            )
        )
    return decisions, gap, after


def advance(job):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        batch = _prepare(conn, job)
    if not batch:
        return
    run, definition, minutes, inserts, ends, windows, stop, done, stride = batch
    decisions, gap, after = _compute(run, definition, minutes, ends, windows, stop, stride)
    attempt, position = windows[-1][:2] if windows else (run["last_attempt"], run["last_position"])
    now = now_ms()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            """UPDATE automation_runs SET status=?,processed_ms=?,last_attempt=?,
                last_position=?,last_gap=?,rearm_at=?,updated_ms=?,generation=generation+1
                WHERE id=? AND generation=? AND status='RUNNING'""",
            (
                "COMPLETE" if done else "RUNNING",
                stop,
                attempt,
                position,
                gap,
                after,
                now,
                run["id"],
                run["generation"],
            ),
        ).rowcount:
            return
        conn.executemany("INSERT INTO automation_minutes VALUES(?,?,?,?)", inserts)
        for digest, close, attempt, pos, end, observed, state, reason, payload, elapsed in decisions:
            conn.execute(
                """INSERT INTO automation_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO NOTHING""",
                (
                    digest,
                    run["recording_id"],
                    run["version_id"],
                    run["feed_id"],
                    close,
                    attempt,
                    pos,
                    end,
                    observed,
                    state,
                    reason,
                    payload,
                ),
            )
            conn.execute(
                "INSERT INTO automation_steps VALUES(?,?,?,?,?)", (run["id"], close, digest, now, elapsed)
            )


LOCK_BACKOFF_BASE = 1
LOCK_BACKOFF_MAX = 30
LOCK_ESCALATE_AFTER = 5


def _is_transient_lock(exc):
    code = getattr(exc, "sqlite_errorcode", None)
    return type(code) is int and (code & 0xFF) in (5, 6)


async def supervise(stop):
    lock_streak = 0
    while not stop.is_set():
        job = None
        delay = LOCK_BACKOFF_BASE
        try:
            job = await owned_thread(pending)
            if job:
                await owned_thread(advance, job)
                lock_streak = 0
                continue
            lock_streak = 0
        except Exception as exc:
            if _is_transient_lock(exc):
                lock_streak += 1
                delay = min(LOCK_BACKOFF_MAX, LOCK_BACKOFF_BASE * (2 ** (lock_streak - 1)))
                if lock_streak >= LOCK_ESCALATE_AFTER:
                    log.error(
                        "Recording strategy processing repeatedly deferred due to database lock "
                        "(streak=%d, retry_in=%ss)",
                        lock_streak,
                        delay,
                    )
                else:
                    log.warning(
                        "Recording strategy processing deferred due to transient database lock "
                        "(streak=%d, retry_in=%ss)",
                        lock_streak,
                        delay,
                    )
            else:
                lock_streak = 0
                log.exception("Recording strategy processing interrupted")
                if job:
                    try:
                        blocked = isinstance(exc, ValueError) and not isinstance(exc, ResourceLimit)
                        await owned_thread(
                            fail,
                            job,
                            str(exc) if blocked else "Processing failed. Retry from checkpoint.",
                            "BLOCKED" if blocked else "ERROR",
                        )
                    except Exception:
                        log.exception("Could not publish automation worker error")
        try:
            await asyncio.wait_for(stop.wait(), delay)
        except TimeoutError:
            pass
