"""Lease decisions are serialized with recorder writes, never inferred for export."""
import asyncio
from contextlib import contextmanager
from threading import Event
import sqlite3

from fastapi import HTTPException

from . import db
from .worker_lifecycle import finish_cleanup

LEASE_MS = 45_000


def expire(conn, now):
    conn.execute("""UPDATE quote_recordings SET state='INTERRUPTED', reason='LEASE_EXPIRED',
                    ended_ms=heartbeat_ms WHERE state='RUNNING' AND heartbeat_ms<=?""",
                 (now - LEASE_MS,))


@contextmanager
def snapshot(clock):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        expired = conn.execute("""SELECT 1 FROM quote_recordings
            WHERE state='RUNNING' AND heartbeat_ms<=?""", (clock()-LEASE_MS,)).fetchone()
        if expired:
            # Drop the WAL snapshot before waiting for a writer. Never upgrade
            # a stale read transaction or return an uncommitted terminal state.
            conn.rollback()
            conn.execute("PRAGMA busy_timeout=1000")
            try:
                conn.execute("BEGIN IMMEDIATE")
                expire(conn, clock())
                conn.commit()
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode & 255 != sqlite3.SQLITE_BUSY:
                    raise
                raise HTTPException(503, "Recording publication pending", headers={"Retry-After":"1"}) from exc
            conn.execute("BEGIN")
        yield conn


async def write_batch(fn, *args):
    # A cancelled await cannot stop an executor thread. Signal it before
    # scheduling stop/shutdown so a staged transaction can still roll back.
    cancelled = Event()
    write = asyncio.create_task(asyncio.to_thread(fn, *args, cancelled=cancelled))
    try:
        return await asyncio.shield(write)
    except asyncio.CancelledError:
        cancelled.set()
        await finish_cleanup(asyncio.gather(write, return_exceptions=True))
        raise


def publish(conn, heartbeat, started, now, cancelled):
    """Check the previous lease after staging every row, immediately before commit."""
    if cancelled is not None and cancelled.is_set():
        conn.execute("ROLLBACK TO publication")
        return False
    if now < started or now - heartbeat >= LEASE_MS:
        conn.execute("ROLLBACK TO publication")
        if now < started:
            conn.execute("""UPDATE quote_recordings SET state='FAILED', reason='CLOCK_DISCONTINUITY',
                            ended_ms=heartbeat_ms WHERE state='RUNNING'""")
        else:
            expire(conn, now)
        return False
    return True
