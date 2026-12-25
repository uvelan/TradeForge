"""Public Binance Spot candles for the research terminal."""

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
import json

import httpx


INTERVALS = {
    "M1": "1m", "M3": "3m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "H4": "4h", "D1": "1d",
}
KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
MAX_RESPONSE_BYTES = 1_000_000


def _fetch_klines(params: dict) -> bytes:
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=8) as client:
        with client.stream(
            "GET", KLINES_URL, params=params, headers={"Accept-Encoding": "identity"}
        ) as response:
            response.raise_for_status()
            encodings = [v.strip().lower() for v in response.headers.get_list("content-encoding") if v.strip()]
            if any(enc != "identity" for enc in encodings):
                raise ValueError("Unsupported Binance content encoding")
            lengths = response.headers.get_list("content-length")
            if len(lengths) > 1:
                raise ValueError("Invalid Binance Content-Length header")
            if len(lengths) == 1:
                raw_length = lengths[0].strip()
                if not raw_length.isascii() or not raw_length.isdigit():
                    raise ValueError("Invalid Binance Content-Length header")
                if int(raw_length) > MAX_RESPONSE_BYTES:
                    raise ValueError("Oversized Binance candle response")
            data = bytearray()
            for chunk in response.iter_raw():
                if len(data) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ValueError("Oversized Binance candle response")
                data.extend(chunk)
            return bytes(data)


def historical_candles(timeframe: str, limit: int) -> list[dict]:
    """Return completed BTC/USDT candles with UTC opening times."""
    cutoff = int(datetime.now(UTC).timestamp() * 1000)
    raw = _fetch_klines({
        "symbol": "BTCUSDT", "interval": INTERVALS[timeframe], "limit": min(limit + 1, 1000),
    })
    payload = json.loads(raw)
    if not isinstance(payload, list):
        raise ValueError("Invalid Binance candle response")
    candles = []
    previous = -1
    for row in payload:
        try:
            opened, closed = int(row[0]), int(row[6])
            opening, high, low, close = (Decimal(row[index]) for index in (1, 2, 3, 4))
        except (IndexError, KeyError, TypeError, ValueError, InvalidOperation) as error:
            raise ValueError("Invalid Binance candle") from error
        prices = (opening, high, low, close)
        if (opened <= previous or closed < opened
                or not all(p.is_finite() and p > 0 for p in prices)
                or not low <= min(opening, close) <= max(opening, close) <= high):
            raise ValueError("Invalid Binance candle bounds or order")
        previous = opened
        if closed < cutoff:
            candles.append({"time": opened // 1000, "open": float(opening), "high": float(high),
                            "low": float(low), "close": float(close)})
    return candles[-limit:]
