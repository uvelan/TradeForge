"""Read complete daily candles using the requested provider's own session labels."""
import asyncio
import lzma
import math
import struct
from datetime import UTC, date, datetime, time, timedelta

import httpx
from fastapi import HTTPException

from .. import market
from ..mt5_session_clock import SESSION_ZONES
from . import providers
from .contracts import IST, check

DAY = struct.Struct(">IIIIIf")


def bar(day, opening, high, low, close, volume):
    o, h, l, c, v = map(float, (opening, high, low, close, volume))
    check(0 < l <= min(o, c) <= max(o, c) <= h < 1e12 and all(map(math.isfinite, (o,h,l,c)))
          and 0 <= v < 1e18, "Invalid daily candle", 502)
    return dict(date=day.isoformat(), open=o, high=h, low=l, close=c, volume=v,
                reported_range=None, factor=1, split=0, dividend=0)


def mt5(req, start, end):
    check(market.mt5_connection()["connected"], "MT5 disconnected", 503)
    meta = {}
    first = int(datetime.combine(start, time(), UTC).timestamp())
    after = int(datetime.combine(end + timedelta(days=1), time(), UTC).timestamp())
    candles = market.mt5_rates(req.symbol, "D1", window=(first, after), provenance=meta)
    zone = SESSION_ZONES.get(meta.get("feed_id"))
    check(zone and meta.get("forex_currencies") == (req.symbol[:3], req.symbol[3:])
          and meta.get("price_basis") == "BID", "Unverified broker instrument or clock", 502)
    check(end < datetime.now(zone).date(), "Incomplete broker day", 502)
    bars = []
    for r in candles:
        check(r["time"] % 86400 == 0, "Unexpected broker day boundary", 502)
        bars.append(bar(datetime.fromtimestamp(r["time"], UTC).date(), r["open"], r["high"],
                        r["low"], r["close"], r["volume"]))
    return bars, dict(timezone=zone.key, exchange=meta["feed_id"], price_type="Bid")


def decode_candles(raw, count, step):
    decoder = lzma.LZMADecompressor(memlimit=32*1024*1024)
    data = decoder.decompress(raw, max_length=(count+1)*DAY.size)
    check(decoder.eof and not decoder.unused_data and len(data) % DAY.size == 0,
          "Malformed daily archive", 502)
    previous = -1
    for offset, o, c, l, h, volume in DAY.iter_unpack(data):
        check(previous < offset < count*step and offset % step == 0, "Invalid archive calendar", 502)
        previous = offset
        if volume == 0 and o == c == l == h:
            continue
        yield offset, o, h, l, c, volume


def decode_year(raw, year, scale):
    for offset, o, h, l, c, volume in decode_candles(raw, 366, 86400):
        day = date(year, 1, 1) + timedelta(days=offset//86400)
        check(day.year == year, "Wrong archive year", 502)
        yield bar(day, o/scale, h/scale, l/scale, c/scale, volume)


def dukascopy(req, start, end):
    bars = []
    check(start.year >= 1970, "Unsupported archive year", 502)
    with httpx.Client(base_url="https://datafeed.dukascopy.com", trust_env=False,
                      timeout=6, follow_redirects=False) as client:
        for year in range(start.year, end.year+1):
            path = f"/datafeed/{req.symbol}/{year}/BID_candles_day_1.bi5"
            with client.stream("GET", path, headers={"Accept-Encoding":"identity"}) as response:
                check(response.status_code != 429, "Dukascopy rate limit", 429)
                response.raise_for_status()
                raw = bytearray()
                for chunk in response.iter_raw():
                    check(len(raw)+len(chunk) <= 65536, "Daily archive too large", 502)
                    raw.extend(chunk)
            bars.extend(r for r in decode_year(raw, year, req.scale)
                        if start.isoformat() <= r["date"] <= end.isoformat())
    return bars, dict(timezone="UTC", exchange="Dukascopy", price_type="Bid")


async def kite(req, start, end):
    bars = []
    async with providers.client(req.venue) as client:
        token, _ = (await providers.instruments(client, [req.symbol], req.venue))[req.symbol]
        cursor = start
        while cursor <= end:
            stop = min(end, cursor + timedelta(days=1999))
            if cursor != start:
                await asyncio.sleep(.55)
            await asyncio.to_thread(providers.throttle, "kite-history", 500)
            data = await providers.get(client, f"/instruments/historical/{token}/day",
                                       {"from":str(cursor)+" 00:00:00", "to":str(stop)+" 23:59:59"})
            for ts, o, h, l, c, v in data["candles"]:
                label = datetime.fromisoformat(ts)
                check(label.utcoffset() == IST.utcoffset(None) and cursor <= label.date() <= stop,
                      "Unexpected Kite session", 502)
                bars.append(bar(label.date(), o, h, l, c, v))
            cursor = stop + timedelta(days=1)
    return bars, dict(timezone="Asia/Kolkata", exchange=req.venue, price_type="Trade", instrument=token)


def read(name, req, start, end):
    if name == "MT5":
        return mt5(req, start, end)
    if name == "Dukascopy":
        return dukascopy(req, start, end)
    if name == "Kite":
        return asyncio.run(kite(req, start, end))
    raise ValueError("Unsupported provider")


ADAPTER_ERRORS = (RuntimeError, ValueError, KeyError, TypeError, AttributeError, IndexError,
                  OverflowError, OSError, httpx.HTTPError, lzma.LZMAError, struct.error, HTTPException)
