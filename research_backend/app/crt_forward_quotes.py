"""Read bounded FX-day quote windows. Never change the terminal account or its symbols."""
from datetime import UTC, datetime, timedelta
from io import BytesIO
import os

import httpx
import numpy as np

from scripts.midnight_archive import check_terminal
from scripts.midnight_exness import month_ticks
from tradeforge.market import MT5Connection

from .market import tick_quote
from .midnight_live import _ticks
from .midnight_market import stamp
from .three_candle_crt import MAX_GAP_MS

DAY = timedelta(days=1)
MAX_ARCHIVE_BYTES = 100_000_000


class Pending(Exception):
    """A source is not yet available through the FX close."""


def weekday(day, step=1):
    while day.weekday() >= 5:
        day += step * DAY
    return day


def windows(day):
    previous = weekday(day - DAY, -1)
    return {
        "prior": ("EURUSD", stamp(previous - DAY, 17), stamp(previous, 17)),
        "primary": ("EURUSD", stamp(day - DAY, 17), stamp(day, 17)),
        "peer": ("GBPUSD", stamp(day - DAY, 17), stamp(day, 17)),
    }


def _metaquotes(mt, day):
    check_terminal(mt)
    result = {}
    for key, (symbol, start, end) in windows(day).items():
        info = mt.symbol_info(symbol)
        if not info or (info.digits, info.point, info.trade_tick_size) != (5, 0.00001, 0.00001):
            raise Pending(f"Check the five-digit {symbol} symbol on MetaQuotes-Demo.")
        check_terminal(mt)
        q = _ticks(mt, symbol, start, end)
        check_terminal(mt)
        if key != "prior" and (not len(q) or q[-1, 0] < end*1000 - MAX_GAP_MS):
            # Distinguish an early market close from a feed that has not caught up.
            latest = tick_quote(symbol, mt.symbol_info_tick(symbol), "MetaQuotes-Demo", datetime.now(UTC))
            check_terminal(mt)
            if datetime.fromisoformat(latest["as_of"]).timestamp() < end:
                raise Pending(f"Waiting for MetaQuotes {symbol} through the FX close.")
        result[key] = q
    return result


def _month(symbol, month):
    name = f"Exness_{symbol}_{month:%Y_%m}.zip"
    url = f"https://ticks.ex2archive.com/ticks/{symbol}/{month:%Y/%m}/{name}"
    raw = bytearray()
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=30) as client:
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
            response.raise_for_status()
            encodings = [v.strip().lower() for v in response.headers.get_list("content-encoding") if v.strip()]
            if any(enc != "identity" for enc in encodings):
                raise ValueError("Unsupported Exness content encoding")
            lengths = response.headers.get_list("content-length")
            if len(lengths) > 1:
                raise ValueError("Invalid monthly archive Content-Length header")
            if len(lengths) == 1:
                raw_length = lengths[0].strip()
                if not raw_length.isascii() or not raw_length.isdigit():
                    raise ValueError("Invalid monthly archive Content-Length header")
                if int(raw_length) > MAX_ARCHIVE_BYTES:
                    raise ValueError("Invalid monthly archive size")
            for chunk in response.iter_raw():
                if len(raw) + len(chunk) > MAX_ARCHIVE_BYTES:
                    raise ValueError("Invalid monthly archive size")
                raw.extend(chunk)
    if not 0 < len(raw) <= MAX_ARCHIVE_BYTES:
        raise ValueError("Invalid monthly archive size")
    return month_ticks(BytesIO(raw), symbol, month)


def _exness(day):
    # A Monday can use a Friday reference from a different month. Slice in UTC.
    cache = {}
    result = {}
    for key, (symbol, start, end) in windows(day).items():
        month = datetime.fromtimestamp(start, UTC).date().replace(day=1)
        last = datetime.fromtimestamp(end, UTC).date().replace(day=1)
        parts = []
        while month <= last:
            if (symbol, month) not in cache:
                cache[symbol, month] = _month(symbol, month)
            ms, bid, ask = cache[symbol, month]
            i, j = ms.searchsorted([start*1000, end*1000])
            parts.append(np.column_stack((ms[i:j], bid[i:j], ask[i:j])))
            month = (month + 31*DAY).replace(day=1)
        if key != "prior" and ms[-1] < end*1000 - MAX_GAP_MS:
            # A closed month can end on a holiday. Require subsequent publication.
            if month > datetime.now(UTC).date():
                raise Pending(f"Waiting for Exness {symbol} through the FX close.")
            _month(symbol, month)
        result[key] = np.concatenate(parts)
    return result


def capture(broker, day):
    if broker == "mt5":
        connection = MT5Connection(os.getenv("TRADEFORGE_MT5_TERMINAL"))
        return connection.read(lambda mt, terminal: _metaquotes(mt, day))
    if broker == "exness":
        return _exness(day)
    raise ValueError("Unsupported forward feed")
