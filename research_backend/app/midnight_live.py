"""Read-only Midnight monitoring against the connected MetaQuotes-Demo feed."""
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import numpy as np

from scripts.midnight_backtest import evaluate
from tradeforge.market import MT5_LOCK

from .market import MT5_DEMO_ZONE, tick_quote
from .midnight_market import NY, aggregate, group_minutes, previous_fx_day, stamp
from .midnight_weekly import calendar_for_day
from .strategy_midnight import RULES, rules_for, source_inputs


def _ticks(mt, symbol, start, end):
    """Read a half-open UTC interval from this feed's broker-wall-time API."""
    utc_start = datetime.fromtimestamp(start, UTC)
    utc_last = datetime.fromtimestamp(end - 1, UTC)
    left = utc_start.astimezone(MT5_DEMO_ZONE).replace(tzinfo=UTC)
    last = utc_last.astimezone(MT5_DEMO_ZONE).replace(tzinfo=UTC)
    offset = left - utc_start
    if offset != last - utc_last:
        raise ValueError("Ambiguous broker clock in requested tick interval")
    ticks = mt.copy_ticks_range(symbol, left, last + timedelta(seconds=1), mt.COPY_TICKS_ALL)
    if ticks is None:
        raise RuntimeError(f"MT5 tick history unavailable for {symbol}: {mt.last_error()}")
    ms = ticks["time_msc"] - int(offset.total_seconds()) * 1000
    mask = (ms >= start * 1000) & (ms < end * 1000)
    ms, bid, ask = ms[mask], ticks["bid"][mask], ticks["ask"][mask]
    if not (np.all(np.isfinite(bid) & np.isfinite(ask) & (bid > 0) & (ask >= bid)) and np.all(ms[1:] >= ms[:-1])):
        raise ValueError(f"Invalid MT5 ticks for {symbol}")
    return np.column_stack((ms, np.rint(bid * 100000).astype("int64"), np.rint(ask * 100000).astype("int64")))


# Reuse completed 30-minute windows across polls and variants. Refetch the live tail.
# Rotate the cache key periodically so recovered broker history can repair a gap.
@lru_cache(maxsize=256)
def _fixed_ticks(mt, symbol, start, end, epoch):
    return _ticks(mt, symbol, start, end)


def _window(mt, symbol, start, end, now):
    chunks = []
    while start < end:
        bound = min(start + 1800, end)
        if bound - start == 1800 and bound + 60 < now:
            chunks.append(_fixed_ticks(mt, symbol, start, bound, now // 900))
        else:
            chunks.append(_ticks(mt, symbol, start, bound))
        start = bound
    return np.concatenate(chunks) if chunks else np.empty((0, 3), dtype=np.int64)


class LiveSession:
    def __init__(self, day, ticks, previous, evening=None):
        self.evening = evening
        self.day = day
        self.parts = {}  # Live observations have no frozen archive partition.
        self.data = ticks, group_minutes(ticks[:, 0], ticks[:, 1]), previous

    def session(self, day, *, external=False):
        if day != self.day:
            raise ValueError("Live session date changed")
        if external:
            q, minutes, previous = self.data
            return q, (self.evening or {}) | minutes, previous
        return self.data


def snapshot(symbol, *, rollover=True, external=False):
    try:
        import MetaTrader5 as mt
    except ImportError as error:
        raise RuntimeError("MetaTrader 5 is unavailable") from error
    with MT5_LOCK:
        if not mt.initialize(timeout=5000):
            raise RuntimeError("MT5 terminal unavailable")
        terminal, account = mt.terminal_info(), mt.account_info()
        if not terminal or not terminal.connected or f"mt5:{getattr(account, 'server', None)}" != RULES["feed"]:
            raise RuntimeError("Connect the MetaQuotes-Demo feed for this saved strategy")
        if not mt.symbol_select(symbol, True):
            raise RuntimeError(f"Symbol {symbol} is unavailable")
        tick = mt.symbol_info_tick(symbol)
        observed = datetime.now(UTC)
        quote = tick_quote(symbol, tick, account.server, observed)
        if quote["stale"]:
            raise RuntimeError(f"Stale MT5 quote for {symbol} at {quote['as_of']}")
        day = observed.astimezone(NY).date()
        quote_time = datetime.fromisoformat(quote["as_of"])
        if day.weekday() >= 5 or quote_time.astimezone(NY).date() != day:
            raise RuntimeError("No current New York weekday session")
        cutoff = min(int(min(observed, quote_time).timestamp()), stamp(day, RULES["end_hour"]) + 60)
        now = int(observed.timestamp())
        ticks = _window(mt, symbol, stamp(day), cutoff + 1, now)
        ticks = ticks[ticks[:, 0] <= cutoff * 1000]
        previous_day = day - timedelta(days=1)
        while previous_day.weekday() >= 5:
            previous_day -= timedelta(days=1)
        start, end = stamp(previous_day - timedelta(days=1), 17), stamp(previous_day, 17)
        prior_ticks = _window(mt, symbol, start, end, now)
        evening = None
        if external:
            pre = _window(mt, symbol, stamp(day - timedelta(days=1), 17), stamp(day), now)
            evening = group_minutes(pre[:, 0], pre[:, 1])
    prior_minutes = group_minutes(prior_ticks[:, 0], prior_ticks[:, 1])
    previous = previous_fx_day(prior_minutes, start, end) if rollover else aggregate(prior_minutes, start, end-start)
    market = LiveSession(day, ticks, previous, evening)
    market.rollover = rollover
    return market, cutoff, quote, observed


def live_evaluation(record, symbol):
    definition = record["definition"]
    _, _, calendar = source_inputs(definition["calendar_mode"], definition["input_pin"], definition["variant"])
    variant = definition["variant"]
    market, cutoff, quote, observed = snapshot(symbol, rollover=definition["input_pin"]["version"] == 3,
                                               external=variant in ("external", "context"))
    if variant != "baseline" and market.rollover:
        calendar = calendar_for_day(market.day, calendar)
    summary, cases = evaluate(market, symbol, market.day, "live", rules_for(variant, definition["input_pin"]), variant, cutoff, calendar)
    start, close = stamp(market.day, RULES["open_hour"]), stamp(market.day, RULES["end_hour"])
    phase = "before_session" if cutoff < start else "session_closed" if cutoff >= close else "in_session"
    if variant != "baseline" and cutoff < start:
        summary["calendar"] = "PENDING_SESSION_OPEN"
    if variant != "baseline" and calendar is not None:
        summary["calendar_sha256"] = calendar.digest
        summary["calendar_at_cutoff"] = calendar.evidence((symbol[:3], symbol[3:]), cutoff,
                                                        RULES["variants"]["strict"]["news_exclusion_minutes"])
    # A monitoring observation has no immutable historical replay locator.
    summary.pop("replay", None)
    for case in cases:
        case.pop("replay", None)
    return dict(mode="live", authority="LIVE_OBSERVATION", strategy_id=record["strategy_id"],
                version=record["version"], version_id=record["version_id"], variant=variant, symbol=symbol,
                day=str(market.day), feed=RULES["feed"], quote=quote, observed_at=observed.isoformat(),
                cutoff=cutoff, phase=phase, summary=summary, cases=cases)
