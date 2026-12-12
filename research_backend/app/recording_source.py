"""Read-only MT5 sampling. A poll is an observation, never a complete tick stream."""
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from time import time_ns

from tradeforge.market import MT5_LOCK

from .market import tick_quote
from .mt5_session_clock import SESSION_ZONES


class FeedChanged(RuntimeError):
    pass


def _feed(mt5):
    server = getattr(mt5.account_info(), "server", None)
    if not isinstance(server, str) or not server.strip():
        raise RuntimeError("No MT5 feed")
    return server, "mt5-" + sha256(("mt5:" + server).encode()).hexdigest()[:12]


def unavailable(symbol):
    return dict(symbol=symbol, received_utc_ms=time_ns() // 1_000_000,
                broker_ms=None, market_utc_ms=None, bid=None, ask=None, quality="UNAVAILABLE")


def _read_symbol(mt5, symbol, server, feed, check):
    check()
    if not mt5.symbol_select(symbol, True):
        return unavailable(symbol)
    check()
    tick = mt5.symbol_info_tick(symbol)
    received = time_ns() // 1_000_000
    if any(type(getattr(tick, key, None)) not in (int, float) for key in ("bid", "ask")):
        return unavailable(symbol)
    raw = getattr(tick, "time_msc", None)
    if raw is None or raw == 0:
        raw = getattr(tick, "time", 0) * 1000
    if type(raw) is not int or not 0 < raw < 32_503_680_000_000:
        return unavailable(symbol)
    quote = tick_quote(symbol, tick, server, datetime.fromtimestamp(received / 1000, UTC))
    market_ms = None
    quality = "CLOCK_UNKNOWN"
    if feed in SESSION_ZONES:
        market_ms = round(datetime.fromisoformat(quote["as_of"]).timestamp() * 1000)
        quality = "STALE" if quote["stale"] else "CURRENT"
    return dict(symbol=symbol, received_utc_ms=received, broker_ms=raw,
                market_utc_ms=market_ms, bid=quote["bid"], ask=quote["ask"], quality=quality)


@contextmanager
def terminal_feed():
    """Keep the source pinned across all symbols in a single MT5 request."""
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise RuntimeError("MT5 unavailable") from exc
    if not MT5_LOCK.acquire(timeout=3):
        raise RuntimeError("MT5 busy")
    try:
        if not mt5.initialize(timeout=2500):
            raise RuntimeError("MT5 unavailable")
        server, feed = _feed(mt5)
        yield mt5, server, feed
        if _feed(mt5)[0] != server:
            raise FeedChanged
    finally:
        MT5_LOCK.release()


def read_quotes(symbols, *, check=lambda: None):
    with terminal_feed() as (mt5, server, feed):
        batch = []
        for symbol in symbols:
            check()
            if _feed(mt5)[0] != server:
                raise FeedChanged
            try:
                batch.append(_read_symbol(mt5, symbol, server, feed, check))
            except TimeoutError:
                raise
            except (RuntimeError, ValueError, TypeError, OverflowError, OSError):
                batch.append(unavailable(symbol))
    return feed, batch
