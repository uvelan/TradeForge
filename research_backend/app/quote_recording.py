"""Bounded server-owned quote recording for the local research terminal."""
import asyncio
import json
import logging
from time import time_ns
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from . import db, recording_source
from .arrival_capture import CaptureClock, CaptureConfig

router = APIRouter(prefix="/api/market/recordings")
LEASE_MS = 45_000
MAX_OUTAGES = 3
log = logging.getLogger(__name__)


class RecordingConfig(BaseModel, extra="forbid", strict=True):
    symbols: list[str] = Field(min_length=1, max_length=8)
    interval_seconds: Literal[1, 2, 5, 10] = 1
    minutes: int = Field(default=30, ge=1, le=480)

    @field_validator("interval_seconds", mode="before")
    @classmethod
    def check_interval(cls, value):
        if type(value) is not int:
            raise ValueError("Expected whole seconds")
        return value

    @field_validator("symbols")
    @classmethod
    def check_symbols(cls, symbols):
        return CaptureConfig.validate_symbols(symbols)


def now_ms():
    return time_ns() // 1_000_000


def _expire(conn, now):
    # Never claim the time after a crash as observed coverage.
    conn.execute("""UPDATE quote_recordings SET state='INTERRUPTED', reason='LEASE_EXPIRED',
                    ended_ms=heartbeat_ms WHERE state='RUNNING' AND heartbeat_ms<=?""",
                 (now - LEASE_MS,))


def claim(config):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = now_ms()
        _expire(conn, now)
        if conn.execute("SELECT 1 FROM quote_recordings WHERE state='RUNNING'").fetchone():
            raise HTTPException(409, "A quote recording is already running")
        key = uuid4().hex
        conn.execute("""INSERT INTO quote_recordings
            (id,symbols,interval_seconds,started_ms,deadline_ms,heartbeat_ms,state)
            VALUES(?,?,?,?,?,?,'RUNNING')""",
            (key, json.dumps(config.symbols), config.interval_seconds, now, now+config.minutes*60_000, now))
    return key


def _finish(conn, key, state, reason, stamp):
    conn.execute("""UPDATE quote_recordings SET state=?,reason=?,ended_ms=?
                    WHERE id=? AND state='RUNNING'""", (state, reason, stamp, key))


def finish(key, state, reason=None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = now_ms()
        _expire(conn, now)
        _finish(conn, key, state, reason, now)


def append_batch(key, feed, batch, missed, exhausted):
    """Fence late reads from a stopped, expired or replaced worker in the write transaction."""
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = now_ms()
        _expire(conn, now)
        row = conn.execute("SELECT * FROM quote_recordings WHERE id=? AND state='RUNNING'", (key,)).fetchone()
        if row is None:
            return False
        if now >= row["deadline_ms"]:
            _finish(conn, key, "COMPLETE", None, row["deadline_ms"])
            return False
        if feed and row["feed_id"] and row["feed_id"] != feed:
            _finish(conn, key, "FAILED", "FEED_CHANGED", now)
            return False
        if [item["symbol"] for item in batch] != json.loads(row["symbols"]):
            raise ValueError("Inconsistent quote batch")
        missing = sum(item["quality"] == "UNAVAILABLE" for item in batch)
        if missing != len(batch) and not feed:
            raise ValueError("Missing quote identity")
        conn.executemany("""INSERT INTO quote_samples
             (recording_id,sequence,symbol,received_utc_ms,broker_ms,market_utc_ms,bid,ask,quality)
             VALUES(:key,:seq,:symbol,:received_utc_ms,:broker_ms,:market_utc_ms,:bid,:ask,:quality)""",
             (dict(item, key=key, seq=row["samples"] + i) for i, item in enumerate(batch, 1)))
        conn.execute("""UPDATE quote_recordings SET heartbeat_ms=?, feed_id=COALESCE(feed_id,?),
                        samples=samples+?, unavailable=unavailable+?, missed_polls=missed_polls+? WHERE id=?""",
                     (now, feed, len(batch), missing, missed, key))
        if exhausted:
            _finish(conn, key, "FAILED", "NO_QUOTES", now)
        return not exhausted


class QuoteRecorder:
    def __init__(self):
        self.tasks = {}
        self.closing = False

    async def start(self, config):
        key = await asyncio.to_thread(claim, config)
        if self.closing:
            await asyncio.to_thread(finish, key, "INTERRUPTED", "SHUTDOWN")
            raise HTTPException(503, "API shutting down")
        task = asyncio.create_task(self._run(key, config))
        self.tasks[key] = task
        task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return key

    async def stop(self, key):
        await asyncio.to_thread(finish, key, "STOPPED")
        task = self.tasks.get(key)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def shutdown(self):
        self.closing = True
        jobs = list(self.tasks.items())
        for key, task in jobs:
            task.cancel()
            await asyncio.to_thread(finish, key, "INTERRUPTED", "SHUTDOWN")
        await asyncio.gather(*(task for _, task in jobs), return_exceptions=True)

    async def _run(self, key, config):
        clock = CaptureClock()
        loop = asyncio.get_running_loop()
        due = loop.time()
        outages = missed = 0
        try:
            end = due + config.minutes * 60
            while True:
                clock.sample()
                if loop.time() >= end:
                    await asyncio.to_thread(finish, key, "COMPLETE")
                    return
                try:
                    feed, batch = await asyncio.wait_for(
                        asyncio.to_thread(recording_source.read_quotes, config.symbols), timeout=12)
                except recording_source.FeedChanged:
                    await asyncio.to_thread(finish, key, "FAILED", "FEED_CHANGED")
                    return
                except TimeoutError:
                    raise
                except (RuntimeError, OSError):
                    feed = None
                    batch = [recording_source.unavailable(symbol) for symbol in config.symbols]
                clock.sample()
                outages = outages + 1 if all(b["quality"] == "UNAVAILABLE" for b in batch) else 0
                if not await asyncio.to_thread(append_batch, key, feed, batch, missed, outages >= MAX_OUTAGES):
                    return
                due += config.interval_seconds
                lag = loop.time() - due
                missed = int(lag // config.interval_seconds) + 1 if lag > 0 else 0
                due += missed * config.interval_seconds
                await asyncio.sleep(max(0, min(due, end) - loop.time()))
        except TimeoutError:
            await asyncio.to_thread(finish, key, "FAILED", "SOURCE_TIMEOUT")
        except Exception as exc:
            reason = "CLOCK_DISCONTINUITY" if str(exc) == "CLOCK_DISCONTINUITY" else "RECORDER_ERROR"
            log.error("Quote recording %s failed (%s)", key, type(exc).__name__)
            await asyncio.to_thread(finish, key, "FAILED", reason)


def _summary(row):
    item = dict(row)
    item["symbols"] = json.loads(item["symbols"])
    if item["state"] == "RUNNING" and item["heartbeat_ms"] <= now_ms() - LEASE_MS:
        item.update(state="INTERRUPTED", reason="LEASE_EXPIRED", ended_ms=item["heartbeat_ms"])
    return item


def detail(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row = conn.execute("SELECT * FROM quote_recordings WHERE id=?", (key,)).fetchone()
        if row is None:
            raise HTTPException(404, "Unknown recording")
        info = _summary(row)
        latest = conn.execute("""SELECT * FROM quote_samples WHERE recording_id=?
                                 ORDER BY sequence DESC LIMIT ?""", (key, len(info["symbols"]))).fetchall()
        return dict(info, latest=[dict(r) for r in reversed(latest)])


@router.post("", status_code=201)
async def start_recording(config: RecordingConfig, request: Request):
    key = await request.app.state.quote_recorder.start(config)
    return await asyncio.to_thread(detail, key)


@router.get("")
def recordings(before: int | None = Query(None, ge=1, le=2**63-1)):
    clause = "WHERE rowid<?" if before else ""
    rows = db.rows(f"SELECT rowid AS cursor,* FROM quote_recordings {clause} ORDER BY rowid DESC LIMIT 21",
                   (before,) if before else ())
    return dict(items=[_summary(row) for row in rows[:20]], next_cursor=rows[19]["cursor"] if len(rows)>20 else None)


@router.get("/{key}")
def inspect_recording(key: str):
    return detail(key)


@router.post("/{key}/stop")
async def stop_recording(key: str, request: Request):
    await request.app.state.quote_recorder.stop(key)
    return await asyncio.to_thread(detail, key)


def sample_page(key, after, through, limit):
    return db.rows("""SELECT * FROM quote_samples WHERE recording_id=? AND sequence>? AND sequence<=?
                      ORDER BY sequence LIMIT ?""", (key, after, through, limit))


@router.get("/{key}/samples")
def samples(key: str, after: int = Query(0, ge=0, le=2**63-1), limit: int = Query(250, ge=1, le=1000)):
    total = detail(key)["samples"]
    page = sample_page(key, after, total, limit)
    return dict(items=page, through=total, next_cursor=page[-1]["sequence"] if page and page[-1]["sequence"]<total else None)


@router.get("/{key}/download")
def download(key: str):
    info = detail(key)
    if info["state"] == "RUNNING":
        raise HTTPException(409, "Stop recording before downloading")
    info.pop("latest")

    def lines():
        yield json.dumps(dict(format="tradeforge.quote-samples.v1", source="MT5", recording=info)) + "\n"
        for offset in range(0, info["samples"], 500):
            page = sample_page(key, offset, info["samples"], 500)
            yield "".join(json.dumps(item, allow_nan=False) + "\n" for item in page)

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="quotes-{key}.jsonl"'})
