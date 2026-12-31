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

from .worker_lifecycle import acquire_or_release, finish_recordings, owned_thread, finish_cleanup
from . import db, recording_candles, recording_source, recording_worker, tick_capture
from .recording_lease import LEASE_MS, write_batch, expire as _expire, publish, snapshot
from .arrival_capture import CaptureClock, CaptureConfig

router = APIRouter(prefix="/api/market/recordings")
MAX_OUTAGES = 3
log = logging.getLogger(__name__)


class RecordingConfig(BaseModel, extra="forbid", strict=True):
    mode: Literal["SAMPLES", "TICKS"] = "SAMPLES"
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


def claim(config, parent=None):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = now_ms()
        return claim_locked(conn, config, parent, now)


def claim_locked(conn, config, parent, now):
    """Caller holds the SQLite writer lock, including for scheduled claims."""
    _expire(conn, now)
    from .markets.stream_plan import available
    available(conn, "MT5", "FX")
    if conn.execute("SELECT 1 FROM quote_recordings WHERE state='RUNNING'").fetchone():
        raise HTTPException(409, "A quote recording is already running")
    key = uuid4().hex
    if parent:
        source, until = tick_capture.recovery_source(conn, parent, now)
        symbols, interval, feed = source["symbols"], source["interval_seconds"], source["feed_id"]
        start = source["cursor_ms"]
    else:
        symbols, interval, feed = json.dumps(config.symbols), config.interval_seconds, None
        start, until = now, now+config.minutes*60_000
    conn.execute("""INSERT INTO quote_recordings
        (id,symbols,interval_seconds,started_ms,deadline_ms,heartbeat_ms,state,feed_id)
        VALUES(?,?,?,?,?,?,'RUNNING',?)""", (key,symbols,interval,now,until,now,feed))
    if parent or config.mode == "TICKS":
        conn.execute("""INSERT INTO tick_runs(recording_id,parent_id,from_ms,until_ms,cursor_ms)
                        VALUES(?,?,?,?,?)""", (key,parent,start,until,start))
        if not parent:
            from .ops_policy import bind_capture
            bind_capture(conn, key)
            from .automation_worker import subscribe
            subscribe(conn, key, config.symbols, start)
            # Freeze the policy in the same transaction as the session, including scheduled starts.
            conn.execute("""INSERT INTO recording_watch_runs(recording_id,revision,origin,processed_ms,state)
                SELECT ?,revision,'CAPTURE',?,'PENDING' FROM recording_watches
                WHERE enabled=1 AND revision=(SELECT MAX(revision) FROM recording_watches)""", (key, start))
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


def append_batch(key, feed, batch, missed, exhausted, *, cancelled=None):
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
        conn.execute("SAVEPOINT publication")
        conn.executemany("""INSERT INTO quote_samples
             (recording_id,sequence,symbol,received_utc_ms,broker_ms,market_utc_ms,bid,ask,quality)
             VALUES(:key,:seq,:symbol,:received_utc_ms,:broker_ms,:market_utc_ms,:bid,:ask,:quality)""",
             (dict(item, key=key, seq=row["samples"] + i) for i, item in enumerate(batch, 1)))
        conn.execute("""UPDATE quote_recordings SET heartbeat_ms=max(heartbeat_ms,?), feed_id=COALESCE(feed_id,?),
                        samples=samples+?, unavailable=unavailable+?, missed_polls=missed_polls+? WHERE id=?""",
                     (now, feed, len(batch), missing, missed, key))
        if exhausted:
            _finish(conn, key, "FAILED", "NO_QUOTES", now)
        return publish(conn, row['heartbeat_ms'], now, now_ms(), cancelled) and not exhausted


class QuoteRecorder:
    def __init__(self, broker_monitor=None):
        self.broker_monitor = broker_monitor
        self.tasks = {}
        self.closing = False

    async def start(self, config, parent=None):
        def abandon(key):
            return owned_thread(finish, key, "INTERRUPTED", "SHUTDOWN")

        key = await acquire_or_release(asyncio.to_thread(claim, config, parent), abandon)
        if parent:
            try:
                info = await owned_thread(detail, key)
                config = RecordingConfig(mode="TICKS", symbols=info["symbols"],
                                         interval_seconds=info["interval_seconds"])
            except BaseException:
                await finish_cleanup(abandon(key))
                raise
        return await self.launch(key, config, recovery=bool(parent))

    async def launch(self, key, config, *, recovery=False):
        if self.closing:
            await owned_thread(finish, key, "INTERRUPTED", "SHUTDOWN")
            raise HTTPException(503, "API shutting down")
        task = asyncio.create_task(self._run(key, config))
        self.tasks[key] = task
        # Never attach a current terminal observation to a historical recovery
        # or start the native terminal for an injected offline source.
        mode = config.mode.lower()
        reader = recording_worker.current_reader(mode)
        if self.broker_monitor and not recovery and reader is recording_worker.READERS[mode]:
            self.broker_monitor.track(task, config.symbols)
        task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return key

    async def stop(self, key):
        task = self.tasks.get(key)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await owned_thread(finish, key, "STOPPED")

    async def shutdown(self):
        self.closing = True
        await finish_cleanup(self._drain())

    async def _drain(self):
        jobs = list(self.tasks.items())
        # As in stop(), let native helpers release their SQLite readers
        # before submitting a write for the final recording state.
        for _, task in jobs:
            task.cancel()
        await asyncio.gather(*(task for _, task in jobs), return_exceptions=True)
        await finish_recordings((key for key, _ in jobs), lambda key: owned_thread(
            finish, key, "INTERRUPTED", "SHUTDOWN"
        ))

    async def _run(self, key, config):
        clock = CaptureClock()
        loop = asyncio.get_running_loop()
        due = loop.time()
        outages = missed = 0
        try:
            if config.mode == "TICKS":
                await tick_capture.run(key, config.interval_seconds)
                return
            end = due + config.minutes * 60
            while True:
                clock.sample()
                if loop.time() >= end:
                    await owned_thread(finish, key, "COMPLETE")
                    return
                try:
                    feed, batch = await recording_worker.request(key, "samples", config.symbols)
                except recording_source.FeedChanged:
                    await owned_thread(finish, key, "FAILED", "FEED_CHANGED")
                    return
                except TimeoutError:
                    raise
                except (RuntimeError, OSError):
                    feed = None
                    batch = [recording_source.unavailable(symbol) for symbol in config.symbols]
                clock.sample()
                outages = outages + 1 if all(b["quality"] == "UNAVAILABLE" for b in batch) else 0
                if not await write_batch(append_batch, key, feed, batch, missed, outages >= MAX_OUTAGES):
                    return
                due += config.interval_seconds
                lag = loop.time() - due
                missed = int(lag // config.interval_seconds) + 1 if lag > 0 else 0
                due += missed * config.interval_seconds
                await asyncio.sleep(max(0, min(due, end) - loop.time()))
        except TimeoutError:
            await owned_thread(finish, key, "FAILED", "SOURCE_TIMEOUT")
        except Exception as exc:
            reason = "CLOCK_DISCONTINUITY" if str(exc) == "CLOCK_DISCONTINUITY" else "RECORDER_ERROR"
            log.error("Quote recording %s failed (%s)", key, type(exc).__name__)
            await owned_thread(finish, key, "FAILED", reason)


def _summary(row):
    item = dict(row)
    item["symbols"] = json.loads(item["symbols"])
    return item


def detail(key):
    with snapshot(now_ms) as conn:
        return read_detail(conn, key)


def read_detail(conn, key):
    row = conn.execute("SELECT * FROM quote_recordings WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Unknown recording")
    info = _summary(row)
    if tick_capture.attach(conn, info):
        return info
    latest = conn.execute("""SELECT * FROM quote_samples WHERE recording_id=?
                             ORDER BY sequence DESC LIMIT ?""", (key, len(info["symbols"]))).fetchall()
    return dict(info, latest=[dict(r) for r in reversed(latest)])


@router.post("", status_code=201)
async def start_recording(config: RecordingConfig, request: Request):
    key = await request.app.state.quote_recorder.start(config)
    return await owned_thread(detail, key)


@router.get("")
def recordings(before: int | None = Query(None, ge=1, le=2**63-1)):
    clause = "WHERE rowid<?" if before else ""
    with snapshot(now_ms) as conn:
        rows = conn.execute(f"""SELECT rowid AS cursor,*,
                   CASE WHEN EXISTS(SELECT 1 FROM tick_runs WHERE recording_id=quote_recordings.id)
                        THEN 'TICKS' ELSE 'SAMPLES' END AS mode
                   FROM quote_recordings {clause} ORDER BY rowid DESC LIMIT 21""",
                   (before,) if before else ()).fetchall()
    return dict(items=[_summary(row) for row in rows[:20]], next_cursor=rows[19]["cursor"] if len(rows)>20 else None)


@router.get("/{key}")
def inspect_recording(key: str):
    return detail(key)


@router.post("/{key}/stop")
async def stop_recording(key: str, request: Request):
    await request.app.state.quote_recorder.stop(key)
    return await owned_thread(detail, key)


def sample_page(key, after, through, limit):
    return db.rows("""SELECT * FROM quote_samples WHERE recording_id=? AND sequence>? AND sequence<=?
                      ORDER BY sequence LIMIT ?""", (key, after, through, limit))


@router.get("/{key}/samples")
def samples(key: str, after: int = Query(0, ge=0, le=2**63-1), limit: int = Query(250, ge=1, le=1000)):
    info = detail(key)
    if "ticks" in info:
        raise HTTPException(409, "Use the tick history endpoint")
    total = info["samples"]
    page = sample_page(key, after, total, limit)
    return dict(items=page, through=total, next_cursor=page[-1]["sequence"] if page and page[-1]["sequence"]<total else None)


@router.post("/{key}/recover", status_code=201)
async def recover(key: str, request: Request):
    child = await request.app.state.quote_recorder.start(None, parent=key)
    return await owned_thread(detail, child)


def tick_page(key, after, through, limit):
    return db.rows("""SELECT * FROM recorded_ticks WHERE recording_id=? AND sequence>? AND sequence<=?
                      ORDER BY sequence LIMIT ?""", (key, after, through, limit))


@router.get("/{key}/ticks")
@router.get("/{key}/windows")
def tick_history(request: Request, key: str, after: int = Query(0, ge=0, le=2**63-1),
                 limit: int = Query(250, ge=1, le=1000)):
    info = detail(key)
    if "ticks" not in info:
        raise HTTPException(409, "This recording contains sampled quotes")
    if request.url.path.endswith("/windows"):
        through = info["ticks"]["attempts"]
        page = db.rows("""SELECT * FROM tick_windows LEFT JOIN tick_window_audit
                          USING(recording_id,attempt) WHERE recording_id=? AND attempt>? AND attempt<=?
                          ORDER BY attempt LIMIT ?""", (key, after, through, limit))
        for row in page:
            row["empty_symbols"] = json.loads(row["empty_symbols"])
        field = "attempt"
    else:
        through = info["samples"]
        page = tick_page(key, after, through, limit)
        field = "sequence"
    cursor = page[-1][field] if page else through
    return dict(items=page, through=through, next_cursor=cursor if cursor < through else None)


@router.get("/{key}/candles")
def recorded_candles(key: str, symbol: str = Query(min_length=1, max_length=32),
                     timeframe: Literal["M1", "M5"] = "M1"):
    return recording_candles.preview(detail(key), symbol, timeframe)


@router.get("/{key}/download")
def download(key: str):
    info = detail(key)
    if info["state"] == "RUNNING":
        raise HTTPException(409, "Stop recording before downloading")
    kind = "ticks" if "ticks" in info else "quotes"
    return StreamingResponse(export_lines(info), media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="{kind}-{key}.jsonl"'})


def export_lines(summary):
    info = summary.copy()
    key = info["id"]
    info.pop("latest")
    # Recovery links are mutable navigation metadata, never part of the original evidence.
    info.pop("recover_until_ms", None)
    info.pop("recovered_by", None)

    is_tick = "ticks" in info
    reader = tick_page if is_tick else sample_page
    schema = "tradeforge.ticks.v1" if is_tick else "tradeforge.quote-samples.v1"

    yield json.dumps(dict(format=schema, source="MT5", recording=info)) + "\n"
    for offset in range(0, info["samples"], 500):
        page = reader(key, offset, info["samples"], 500)
        yield "".join(json.dumps(item, allow_nan=False) + "\n" for item in page)
