"""Read-only MT5 connectivity samples. Never a price or execution authority."""
import asyncio
from datetime import UTC, datetime
from hashlib import sha256
import logging
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Query, Request, Response
from tradeforge.market import MT5_LOCK
from .worker_lifecycle import owned_thread, finish_cleanup
from . import db
from .market import tick_quote
from .mt5_session_clock import SESSION_ZONES
from .strategy_midnight import REFERENCE_RULES


router = APIRouter(prefix="/api/market/mt5")
CADENCE = 2
LEASE = 10
MAX_SAMPLE_AGE_MS = 3 * CADENCE * 1000
QUOTE_LIMIT_MS = REFERENCE_RULES["variants"]["reference"]["quote_max_age_ms"]
RETENTION_MS = 7 * 86400 * 1000
RETENTION_PRUNE_INTERVAL = 300.0
_last_prune_monotonic: float | None = None
_monotonic = time.monotonic
log = logging.getLogger(__name__)


def now_ms():
    return time.time_ns() // 1_000_000


def empty(symbols, reason, connection="UNKNOWN"):
    observed = now_ms()
    return {s: dict(symbol=s, observed_ms=observed, connection=connection,
                    feed_id=None, quote_ms=None, reason=reason) for s in symbols}


def read_terminal(mt, symbols):
    if not mt.initialize(timeout=1500):
        return empty(symbols, "TERMINAL_UNAVAILABLE")
    flag = getattr(mt.terminal_info(), "connected", None)
    if flag is False:
        return empty(symbols, "BROKER_DISCONNECTED", "DISCONNECTED")
    if flag is not True:
        return empty(symbols, "NO_TERMINAL_STATUS")
    server = getattr(mt.account_info(), "server", None)
    if not isinstance(server, str) or not server.strip():
        return empty(symbols, "NO_FEED_IDENTITY")
    feed = "mt5-" + sha256(("mt5:"+server).encode()).hexdigest()[:12]
    samples = empty(symbols, None, "CONNECTED")
    for symbol, sample in samples.items():
        sample["feed_id"] = feed
        if feed not in SESSION_ZONES:
            sample["reason"] = "UNVERIFIED_QUOTE_CLOCK"
            continue
        try:
            # No symbol_select or subscription changes. Missing ticks do not
            # turn the independent terminal status into a disconnect.
            tick = mt.symbol_info_tick(symbol)
            quote = tick_quote(symbol, tick, server, datetime.now(UTC))
            sample["quote_ms"] = round(datetime.fromisoformat(quote["as_of"]).timestamp()*1000)
        except (RuntimeError, AttributeError, TypeError, ValueError, OSError, OverflowError):
            sample["reason"] = "QUOTE_UNAVAILABLE"
    flag = getattr(mt.terminal_info(), "connected", None)
    if flag is False:
        return empty(symbols, "BROKER_DISCONNECTED", "DISCONNECTED")
    if flag is not True or getattr(mt.account_info(), "server", None) != server:
        return empty(symbols, "UNSTABLE_FEED")
    observed = now_ms()
    for sample in samples.values():
        sample["observed_ms"] = observed
        if sample["quote_ms"] is not None and sample["quote_ms"] > observed:
            sample["reason"] = "FUTURE_QUOTE"
    return samples


def probe(symbols):
    try:
        import MetaTrader5 as mt
        if not MT5_LOCK.acquire(timeout=0.15):
            return empty(symbols, "TERMINAL_BUSY")
        try:
            return read_terminal(mt, symbols)
        finally:
            MT5_LOCK.release()
    except Exception:
        # A failed IPC call is not evidence that the broker disconnected.
        return empty(symbols, "PROBE_UNAVAILABLE")


def describe(sample, now):
    elapsed = now - sample["observed_ms"]
    result = dict(sample, sample_age_ms=elapsed, ttl_ms=MAX_SAMPLE_AGE_MS,
                  quote_limit_ms=QUOTE_LIMIT_MS, quote_age_ms=None, freshness="UNKNOWN")
    if not 0 <= elapsed <= MAX_SAMPLE_AGE_MS:
        result.update(connection="UNKNOWN", reason="HEARTBEAT_EXPIRED")
    elif sample["quote_ms"] is not None:
        # A future label remains unverified even after the wall clock catches
        # up. Only a subsequent valid sample can establish freshness.
        if sample["quote_ms"] > sample["observed_ms"]:
            result["clock_lead_ms"] = sample["quote_ms"] - sample["observed_ms"]
        else:
            age = now - sample["quote_ms"]
            result.update(quote_age_ms=age, freshness="FRESH" if age <= QUOTE_LIMIT_MS else "STALE")
    return result


def prune_history(cutoff_ms: int | None = None) -> int:
    cutoff = (now_ms() - RETENTION_MS) if cutoff_ms is None else cutoff_ms
    with db.transaction() as conn:
        conn.execute("PRAGMA busy_timeout=200")
        cursor = conn.execute("DELETE FROM broker_heartbeats WHERE observed_ms < ?", (cutoff,))
        return cursor.rowcount


def record(samples):
    global _last_prune_monotonic
    with db.transaction() as conn:
        conn.execute("PRAGMA busy_timeout=200")
        conn.executemany("""INSERT INTO broker_heartbeats
            (symbol,observed_ms,feed_id,connection,quote_ms,reason)
            VALUES (:symbol,:observed_ms,:feed_id,:connection,:quote_ms,:reason)""", samples.values())
    now = _monotonic()
    if _last_prune_monotonic is None or now - _last_prune_monotonic >= RETENTION_PRUNE_INTERVAL:
        _last_prune_monotonic = now
        try:
            prune_history()
        except sqlite3.Error:
            log.warning("Broker heartbeat retention prune deferred")


class Monitor:
    """One sampler per app, shared across tabs. No terminal access before demand."""
    def __init__(self):
        self.leases = {}
        self.latest = {}
        self.task = None
        self.recordings = {}
        self.closing = False

    def ensure_running(self):
        if self.closing:
            return
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.sample())

    def track(self, task, symbols):
        """Keep recording probes independent of browser polling and recorder leases."""
        if self.closing:
            return
        self.recordings[task] = tuple(symbols)
        task.add_done_callback(lambda done: self.recordings.pop(done, None))
        self.ensure_running()

    async def observe(self, symbol):
        if self.closing:
            return dict(symbol=symbol, connection="UNKNOWN", freshness="UNKNOWN",
                        reason="SHUTTING_DOWN", observed_ms=None, ttl_ms=MAX_SAMPLE_AGE_MS,
                        quote_limit_ms=QUOTE_LIMIT_MS)
        now = time.monotonic()
        self.leases = {s:stop for s,stop in self.leases.items() if stop > now}
        if symbol not in self.leases:
            if len(self.leases) >= 16:
                raise HTTPException(429, "Too many monitored instruments")
            self.latest.pop(symbol, None)
        self.leases[symbol] = now + LEASE
        self.ensure_running()
        if symbol not in self.latest:
            return dict(symbol=symbol, connection="UNKNOWN", freshness="UNKNOWN",
                        reason="STARTING", observed_ms=None, ttl_ms=MAX_SAMPLE_AGE_MS,
                        quote_limit_ms=QUOTE_LIMIT_MS)
        return describe(self.latest[symbol], now_ms())

    async def sample(self):
        while not self.closing:
            start = time.monotonic()
            symbols = {s for s,stop in self.leases.items() if stop > start}
            for active in self.recordings.values():
                symbols.update(active)
            symbols = tuple(sorted(symbols))
            self.latest = {s:r for s,r in self.latest.items() if s in symbols}
            if not symbols:
                return
            probe_task = asyncio.create_task(asyncio.to_thread(probe, symbols))
            try:
                samples = await asyncio.shield(probe_task)
            except asyncio.CancelledError:
                await asyncio.gather(probe_task, return_exceptions=True)
                raise
            if self.closing:
                return
            if time.monotonic()-start > MAX_SAMPLE_AGE_MS/1000:
                samples = empty(symbols, "PROBE_TIMEOUT")
            try:
                await owned_thread(record, samples)
            except sqlite3.Error:
                log.warning("Broker heartbeat history unavailable")
                for sample in samples.values():
                    sample["history_unavailable"] = True
            self.latest.update(samples)
            await asyncio.sleep(max(0, CADENCE-(time.monotonic()-start)))

    async def shutdown(self):
        self.closing = True
        await finish_cleanup(self._drain())

    async def _drain(self):
        self.leases.clear()
        self.recordings.clear()
        task = self.task
        if task is not None:
            if not task.done() and task.cancelling() == 0:
                task.cancel()
            try:
                await asyncio.gather(task, return_exceptions=True)
            finally:
                if self.task is task:
                    self.task = None


Symbol = Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._#+-]*$")


@router.get("/heartbeat")
async def heartbeat(request: Request, response: Response, symbol: str = Symbol):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.broker_monitor.observe(symbol)


@router.get("/heartbeat/history")
def history(symbol: str = Symbol, limit: int = Query(60, ge=1, le=1800)):
    with db.transaction() as conn:
        rows = conn.execute("""SELECT symbol,observed_ms,feed_id,connection,quote_ms,reason
            FROM broker_heartbeats WHERE symbol=? AND observed_ms>=?
            ORDER BY observed_ms DESC LIMIT ?""",(symbol,now_ms()-RETENTION_MS,limit)).fetchall()
    return [describe(dict(row), row["observed_ms"]) for row in rows]
