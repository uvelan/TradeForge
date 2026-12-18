"""Bounded, profile-local clock evidence for the independent health display."""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import HTTPException

from tradeforge import supervisor_lock
from . import db, job_ownership, venue_clock

VENUES = ("FX", "NSE", "BSE")
HEARTBEAT_SECONDS = 15
CLOCK_STATES = {
    "OPEN": ("READY", "SESSION_OPEN"),
    "CLOSED": ("CLOSED", "SESSION_CLOSED"),
    "UNKNOWN": ("DEGRADED", "UNKNOWN_CALENDAR"),
}
log = logging.getLogger(__name__)


def _row(venue, state, reason, boundary=None):
    return dict(venue=venue, state=state, reason=reason,
                next_retry=datetime.fromtimestamp(boundary / 1000, UTC).isoformat()
                if boundary is not None else None,
                queue_depth=None, lag_ms=None, data_age_ms=None)


def _calendar(now):
    rows = []
    with db.transaction() as conn:
        conn.execute("BEGIN")
        for venue in VENUES:
            try:
                clock = venue_clock.market(conn, venue, now)
                rows.append(_row(venue, *CLOCK_STATES[clock["state"]], clock["next_ms"]))
            except (KeyError, ValueError, TypeError, HTTPException):
                rows.append(_row(venue, "DEGRADED", "UNKNOWN_CALENDAR"))
    return rows


def snapshot(root, now, previous=None, *, stopping=False):
    if now.utcoffset() is None:
        raise ValueError("Clock requires an offset")
    stamp = now.astimezone(UTC).isoformat()
    generation = supervisor_lock.generation()
    enabled = False
    if stopping:
        venues = [_row(v, "STOPPED", "STOPPED") for v in VENUES]
    elif not generation or not supervisor_lock.worker_allowed(root):
        venues = [_row(v, "WARMING", "AWAITING_ACK") for v in VENUES]
    else:
        try:
            venues = _calendar(now)
        except Exception:
            venues = [_row(v, "DEGRADED", "DATABASE_UNAVAILABLE") for v in VENUES]
        try:
            enabled = any(j["owner"] == "MANAGED" and j["enabled"]
                          for j in job_ownership.preview()["jobs"])
        except Exception:
            enabled = None
    events = list(previous["events"]) if previous and previous["generation"] == generation else []
    for row in venues:
        event = {k: row[k] for k in ("venue", "state", "reason", "next_retry")}
        before = next((e for e in reversed(events) if e["venue"] == row["venue"]), None)
        if not before or any(before[k] != value for k, value in event.items()):
            events.append(dict(at=stamp, **event))
    return dict(version=1, generation=generation, heartbeat=stamp, venues=venues,
                events=events[-50:], managed_jobs=enabled)


async def publish(stop, initialized):
    root = db.DATABASE.parent.parent
    previous = None
    while True:
        stopping = stop.is_set()
        current = await asyncio.to_thread(snapshot, root, datetime.now(UTC), previous, stopping=stopping)
        try:
            await asyncio.to_thread(supervisor_lock.write_json, root, "venue-status.json", current)
        except (OSError, RuntimeError):
            log.warning("Venue status publication unavailable")
        previous = current
        initialized.set()
        if stopping:
            return
        try:
            warming = any(v["reason"] == "AWAITING_ACK" for v in current["venues"])
            await asyncio.wait_for(stop.wait(), timeout=1 if warming else HEARTBEAT_SECONDS)
        except TimeoutError:
            pass


@asynccontextmanager
async def workers():
    stop = asyncio.Event()
    initialized = asyncio.Event()
    tasks = (asyncio.create_task(job_ownership.supervise(stop)),
             asyncio.create_task(publish(stop, initialized)))
    try:
        await asyncio.wait_for(initialized.wait(), timeout=10)
        yield
    finally:
        stop.set()
        await asyncio.gather(*tasks)
