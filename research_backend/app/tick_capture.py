"""Transactional checkpoints, overlap reconciliation and bounded tick backfill."""
import asyncio
import json
from dataclasses import dataclass, replace
from time import time_ns

from fastapi import HTTPException

from . import db, recording_worker, tick_history
from .arrival_capture import CaptureClock
from .recording_source import FeedChanged
from .recording_engine import update_minutes, watch_close
from .recording_lease import LEASE_MS, write_batch, expire, publish
from .tick_history import OVERLAP_MS, WINDOW_MS, TickIntegrityError

MAX_FAILURES = 5
MAX_SESSION_TICKS = 2_000_000


def recovery_end(row, now):
    # A manual stop bounds a live session. A child always covers its original
    # historical target, even if the operator stopped that backfill early.
    if row["state"] == "STOPPED" and not row["parent_id"]:
        return min(row["until_ms"], row["ended_ms"])
    return min(row["until_ms"], now)


def recovery_source(conn, parent, now):
    row = conn.execute("""SELECT r.*, t.cursor_ms, t.until_ms, t.parent_id FROM quote_recordings r
        JOIN tick_runs t ON t.recording_id=r.id WHERE r.id=?""", (parent,)).fetchone()
    if not row:
        raise HTTPException(404, "Tick recording unavailable")
    end = recovery_end(row, now)
    if (row["state"] == "RUNNING" or not row["feed_id"] or row["cursor_ms"] >= end
            or conn.execute("SELECT 1 FROM tick_runs WHERE parent_id=?", (parent,)).fetchone()):
        raise HTTPException(409, "No unclaimed tick interval with a pinned feed")
    return row, end


def attach(conn, info):
    key = info["id"]
    run = conn.execute("SELECT * FROM tick_runs WHERE recording_id=?", (key,)).fetchone()
    if not run:
        return False
    info.update(mode="TICKS", ticks=dict(run))
    if info["state"] != "RUNNING" and info["feed_id"]:
        child = conn.execute("SELECT recording_id FROM tick_runs WHERE parent_id=?", (key,)).fetchone()
        if child:
            info["recovered_by"] = child[0]
        else:
            end = recovery_end(info | dict(run), time_ns() // 1_000_000)
            if end > run["cursor_ms"]:
                info["recover_until_ms"] = end
    latest = []
    for symbol in info["symbols"]:
        row = conn.execute("""SELECT * FROM recorded_ticks WHERE recording_id=? AND symbol=?
                        ORDER BY market_utc_ms DESC, ordinal DESC LIMIT 1""", (key, symbol)).fetchone()
        if row:
            latest.append(dict(row))
    info["latest"] = latest
    return True


@dataclass(frozen=True)
class Window:
    key: str
    symbols: list[str]
    feed: str | None
    start: int
    cursor: int
    end: int
    attempt: int
    retry: bool
    catchup: bool
    requested_end: int
    subdivisions: int = 0
    rejected_rows: int = 0


def next_window(key, now):
    row = db.one("""SELECT r.symbols, r.feed_id, t.* FROM quote_recordings r
        JOIN tick_runs t ON r.id=t.recording_id WHERE r.id=? AND r.state='RUNNING'""", (key,))
    if not row:
        return None
    cursor = row["cursor_ms"]
    target = min(row["until_ms"], now)
    if cursor >= target:
        # A completed cursor and terminal state commit together. An active
        # worker can hit this only if the wall clock regressed before sampling.
        raise ValueError("CLOCK_DISCONTINUITY")
    end = min(target, cursor+WINDOW_MS)
    return Window(key, json.loads(row["symbols"]), row["feed_id"], max(row["from_ms"], cursor-OVERLAP_MS),
                  cursor, end, row["attempts"]+1, bool(row["retries"]), end < target, end)


def smaller(window, count):
    # MT5 rounds both bounds out to seconds. Keep the entire reconciliation
    # prefix, halving only the unread seconds. At most five splits for 31 s.
    first = window.cursor // 1000
    seconds = (window.end + 999) // 1000 - first
    if seconds <= 1:
        return None
    return replace(window, end=(first + seconds//2)*1000, catchup=True,
                   subdivisions=window.subdivisions+1, rejected_rows=window.rejected_rows+count)


def _novel(conn, window, ticks):
    previous = {}
    for symbol in window.symbols:
        for row in conn.execute("""SELECT * FROM recorded_ticks WHERE recording_id=? AND symbol=?
                AND market_utc_ms>=? AND market_utc_ms<?""", (window.key, symbol, window.start, window.cursor)):
            if len(previous) >= tick_history.MAX_TICKS:
                raise TickIntegrityError("HISTORY_CHANGED")
            previous[symbol, row["market_utc_ms"], row["ordinal"]] = tuple(row[k] for k in
                ("broker_ms", "bid", "ask", "last", "volume", "volume_real", "flags"))
    new = []
    for tick in ticks:
        if tick.symbol not in window.symbols or not window.start <= tick.market_utc_ms < window.end:
            raise TickIntegrityError("INVALID_TICK")
        stored = previous.pop(tick.identity, None)
        if stored is None:
            new.append(tick)
        elif stored != tick.values:
            raise TickIntegrityError("HISTORY_CHANGED")
    if previous:
        raise TickIntegrityError("HISTORY_CHANGED")
    return new


def commit(window, feed, ticks, error=None, *, cancelled=None):
    """Publish a whole multi-symbol read or record a failed attempt with no cursor movement."""
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time_ns() // 1_000_000
        row = conn.execute("""SELECT r.samples, r.heartbeat_ms, r.feed_id, t.* FROM quote_recordings r
            JOIN tick_runs t ON t.recording_id=r.id WHERE r.id=? AND r.state='RUNNING'""", (window.key,)).fetchone()
        if not row or row["attempts"]+1 != window.attempt or row["cursor_ms"] != window.cursor:
            return False
        if now-row["heartbeat_ms"] >= LEASE_MS:
            expire(conn, now)
            return False
        conn.execute("SAVEPOINT publication")
        if not error and (not feed or row["feed_id"] and row["feed_id"] != feed):
            error = "FEED_CHANGED"
        new = []
        if not error:
            try:
                new = _novel(conn, window, ticks)
                if row["samples"] + len(new) > MAX_SESSION_TICKS:
                    raise TickIntegrityError("TICK_LIMIT")
            except TickIntegrityError as exc:
                error, new = str(exc), []
        duplicates = 0 if error else len(ticks)-len(new)
        present = {t.symbol for t in ticks if t.market_utc_ms >= window.cursor}
        empty = [] if error else [s for s in window.symbols if s not in present]
        recovered = not error and window.retry
        status = error or ("RECOVERED" if recovered else "READ")
        conn.execute("""INSERT INTO tick_windows
            (recording_id,attempt,from_ms,cursor_ms,until_ms,committed_ms,status,added,duplicates,empty_symbols)
            VALUES(?,?,?,?,?,?,?,?,?,?)""", (window.key,window.attempt,window.start,window.cursor,
            window.end,now,status,len(new),duplicates,json.dumps(empty)))
        conn.executemany("""INSERT INTO recorded_ticks
            (recording_id,sequence,attempt,symbol,market_utc_ms,ordinal,broker_ms,bid,ask,last,volume,
             volume_real,flags,received_utc_ms,late) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ((window.key,row["samples"]+i,window.attempt,*tick.identity,*tick.values,
              tick.received_utc_ms,int(tick.market_utc_ms < window.cursor)) for i,tick in enumerate(new,1)))
        conn.execute("""INSERT INTO tick_window_audit
            (recording_id,attempt,requested_until_ms,subdivisions,returned_rows,rejected_rows,late_count,remaining_ms)
            VALUES(?,?,?,?,?,?,?,?)""",
            (window.key,window.attempt,window.requested_end,window.subdivisions,
             getattr(ticks, "returned", len(ticks)),window.rejected_rows,
             sum(t.market_utc_ms < window.cursor for t in new),
             row["until_ms"]-(window.cursor if error else window.end)))
        if not error and new:
            update_minutes(conn, window.key, row["samples"], new, window.cursor)
        if not error:
            watch_close(conn, window, row["from_ms"], now)
        retries = row["retries"]+1 if error=="SOURCE_UNAVAILABLE" else 0
        cursor = window.cursor if error else window.end
        conn.execute("""UPDATE tick_runs SET cursor_ms=?, attempts=?, retries=?, last_error=?,
                recovered_windows=recovered_windows+?, duplicates=duplicates+?, empty_reads=empty_reads+?
                WHERE recording_id=?""", (cursor, window.attempt, retries, error, int(recovered),
                duplicates, len(empty), window.key))
        state = "RUNNING"
        if error and (error != "SOURCE_UNAVAILABLE" or retries >= MAX_FAILURES):
            state = "FAILED"
        elif cursor == row["until_ms"]:
            state = "COMPLETE"
        conn.execute("""UPDATE quote_recordings SET heartbeat_ms=max(heartbeat_ms,?),feed_id=COALESCE(feed_id,?),
                samples=samples+?,state=?,reason=?,ended_ms=? WHERE id=?""", (now, None if error else feed,
                len(new),state,error if state=="FAILED" else None,None if state=="RUNNING" else now,window.key))
        return publish(conn, row["heartbeat_ms"], now, time_ns() // 1_000_000, cancelled) and state == "RUNNING"


async def run(key, interval):
    clock = CaptureClock()
    start, _ = clock.sample()
    meta = await asyncio.to_thread(db.one, "SELECT until_ms,parent_id FROM tick_runs WHERE recording_id=?", (key,))
    if not meta["parent_id"]:
        await asyncio.sleep(max(0, min(interval, (meta["until_ms"]-start)/1000)))
    while True:
        now, _ = clock.sample()
        window = await asyncio.to_thread(next_window, key, now)
        if window is None:
            return
        feed, ticks, error = None, [], None
        try:
            while True:
                try:
                    feed, ticks = await recording_worker.request(
                        key, "ticks", window.symbols, window.start, window.end, window.feed)
                    break
                except tick_history.RequestLimit as exc:
                    reduced = smaller(window, exc.count)
                    if reduced is None:
                        ticks = tick_history.TickBatch([], exc.count)
                        error = "SOURCE_CAPACITY"
                        break
                    clock.sample()
                    window = reduced
                    await asyncio.sleep(0)
        except FeedChanged:
            error = "FEED_CHANGED"
        except TickIntegrityError as exc:
            error = str(exc)
        except TimeoutError:
            error = "SOURCE_TIMEOUT"
        except (OSError, RuntimeError):
            error = "SOURCE_UNAVAILABLE"
        after, _ = clock.sample()
        if not await write_batch(commit, window, feed, ticks, error):
            return
        if error:
            await asyncio.sleep(min(interval, 2))
        elif window.catchup:
            await asyncio.sleep(0.05)
        else:
            due = min(window.end+interval*1000, meta["until_ms"])
            await asyncio.sleep(max(0, (due-after)/1000))
