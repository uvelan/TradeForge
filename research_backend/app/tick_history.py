"""Read bounded, half-open MT5 tick intervals using the verified broker clock."""
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from numbers import Integral, Real
from time import time_ns

from .mt5_session_clock import SESSION_ZONES, broker_wall_label, wall_label_utc
from .recording_source import FeedChanged, terminal_feed, _feed

MAX_TICKS = 50_000
WINDOW_MS = 30_000
OVERLAP_MS = 2_000


class TickIntegrityError(ValueError):
    """A terminal response that must never advance the cursor."""


@dataclass(frozen=True, slots=True)
class Tick:
    symbol: str
    market_utc_ms: int
    broker_ms: int
    received_utc_ms: int
    ordinal: int
    bid: float
    ask: float
    last: float
    volume: int
    volume_real: float
    flags: int

    @property
    def identity(self):
        return self.symbol, self.market_utc_ms, self.ordinal

    @property
    def values(self):
        return self.broker_ms, self.bid, self.ask, self.last, self.volume, self.volume_real, self.flags


class RequestLimit(TickIntegrityError):
    def __init__(self, count):
        super().__init__("REQUEST_LIMIT")
        self.count = count


class TickBatch(list):
    """The terminal can return more rows than the half-open selection."""
    def __init__(self, rows, returned):
        super().__init__(rows)
        self.returned = returned


def _integer(value):
    if isinstance(value, bool) or not isinstance(value, Integral) or not 0 <= int(value) < 2**63:
        raise TickIntegrityError("INVALID_TICK")
    return int(value)


def _price(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value) or value < 0:
        raise TickIntegrityError("INVALID_TICK")
    return float(value)


def _bounds(feed, start, end):
    if feed not in SESSION_ZONES:
        raise TickIntegrityError("UNVERIFIED_CLOCK")
    first, last = start // 1000, (end - 1) // 1000
    left, right = (broker_wall_label(t, feed) for t in (first, last))
    zone = SESSION_ZONES[feed]
    if (left-first != right-last or wall_label_utc(left, zone) != first
            or wall_label_utc(right, zone) != last):
        raise TickIntegrityError("AMBIGUOUS_CLOCK")
    return datetime.fromtimestamp(left, UTC), datetime.fromtimestamp(right+1, UTC), (left-first)*1000


def _parse(symbol, rows, start, end, offset, received):
    previous = None
    ordinal = 0
    for row in rows:
        raw = _integer(row["time_msc"])
        stamp = raw - offset
        if not start <= stamp < end:
            # The API returns whole seconds, including the right boundary.
            if not start//1000*1000 <= stamp <= ((end+999)//1000)*1000+999:
                raise TickIntegrityError("TICK_CLOCK_MISMATCH")
            continue
        if previous is not None and stamp < previous:
            raise TickIntegrityError("UNORDERED_TICKS")
        ordinal = ordinal+1 if stamp == previous else 0
        previous = stamp
        bid, ask = _price(row["bid"]), _price(row["ask"])
        if not 0 < bid <= ask:
            raise TickIntegrityError("INVALID_TICK")
        yield Tick(symbol, stamp, raw, received, ordinal, bid, ask, _price(row["last"]),
                   _integer(row["volume"]), _price(row["volume_real"]), _integer(row["flags"]))


def read_ticks(symbols, start, end, expected_feed, *, check=lambda: None):
    if not 0 < end-start <= WINDOW_MS+OVERLAP_MS:
        raise TickIntegrityError("INVALID_WINDOW")
    ticks = []
    count = 0
    with terminal_feed() as (mt5, _, feed):
        if expected_feed and expected_feed != feed:
            raise FeedChanged
        if not getattr(mt5.terminal_info(), "connected", False):
            raise RuntimeError("Terminal disconnected")
        left, right, offset = _bounds(feed, start, end)
        for symbol in symbols:
            check()
            if _feed(mt5)[1] != feed:
                raise FeedChanged
            if not getattr(mt5.terminal_info(), "connected", False):
                raise RuntimeError("Terminal disconnected")
            check()
            if not mt5.symbol_select(symbol, True):
                raise RuntimeError("Symbol unavailable")
            check()
            rows = mt5.copy_ticks_range(symbol, left, right, mt5.COPY_TICKS_ALL)
            received = time_ns() // 1_000_000
            if rows is None:
                raise RuntimeError("History unavailable")
            count += len(rows)
            if count > MAX_TICKS:
                raise RequestLimit(count)
            try:
                ticks.extend(_parse(symbol, rows, start, end, offset, received))
            except TickIntegrityError:
                raise
            except (KeyError, ValueError, TypeError, IndexError, OverflowError) as exc:
                raise TickIntegrityError("INVALID_TICK") from exc
        if not getattr(mt5.terminal_info(), "connected", False):
            raise RuntimeError("Terminal disconnected")
    # Preserve terminal order within a millisecond. Tie order across symbols is local.
    ticks.sort(key=lambda tick: tick.market_utc_ms)
    return feed, TickBatch(ticks, count)
