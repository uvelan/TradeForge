"""Authenticated read-only adapters. Account IDs, tokens and raw errors stay server-side."""

import asyncio
import csv
import io
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import time_ns

import httpx
from fastapi import HTTPException

from .. import db
from . import kite_store
from .contracts import IST, Instrument, check, digest, timestamp, units

KITE = "https://api.kite.trade"
PRACTICE = "https://api-fxpractice.oanda.com/v3"
STREAM = "https://stream-fxpractice.oanda.com/v3"


def now():
    return time_ns() // 1_000_000


_token = None
_token_expiry = None
_kite = None
_kite_source = None
_upstox = None
_upstox_source = None
_kite_fields = {"KITE_API_KEY": "api_key", "KITE_API_SECRET": "api_secret", "KITE_USER_ID": "user_id"}


def kite_source():
    if any(os.environ.get("TRADEFORGE_" + k, "").strip()
           for k in (*_kite_fields, "KITE_ACCESS_TOKEN")):
        return "environment"
    return _kite_source


def load_kite():
    global _kite, _kite_source, _token, _token_expiry
    _kite = _kite_source = _token = _token_expiry = None
    if kite_source() == "environment":
        return
    try:
        _kite = kite_store.load()
        if _kite:
            _kite_source = "windows"
    except (OSError, ValueError):
        _kite_source = "unreadable"


def upstox_source():
    if os.environ.get("TRADEFORGE_UPSTOX_ACCESS_TOKEN", "").strip():
        return "environment"
    return _upstox_source


def load_upstox():
    global _upstox, _upstox_source
    _upstox = _upstox_source = None
    if upstox_source() == "environment":
        return
    try:
        _upstox = kite_store.load(upstox=True)
        if _upstox:
            _upstox_source = "windows"
    except (OSError, ValueError):
        _upstox_source = "unreadable"


def env(key):
    if key == "UPSTOX_ACCESS_TOKEN" and _upstox and upstox_source() != "environment":
        return _upstox.token
    if key == "KITE_ACCESS_TOKEN" and _token is not None:
        return "" if _token_expiry is not None and now() >= _token_expiry else _token
    if key in _kite_fields and _kite is not None:
        return getattr(_kite, _kite_fields[key])
    return os.environ.get("TRADEFORGE_" + key, "").strip()


def configured(venue):
    if venue != "FX":
        return bool(re.fullmatch("[A-Za-z0-9]+", env("KITE_API_KEY")) and env("KITE_ACCESS_TOKEN"))
    return bool(re.fullmatch("[0-9-]{5,50}", env("OANDA_PRACTICE_ACCOUNT")) and env("OANDA_PRACTICE_TOKEN"))


def identity(venue):
    if venue != "FX":
        return digest([env("KITE_API_KEY"), env("KITE_ACCESS_TOKEN")])
    # Keep unresolved demo submissions fenced through a token rotation.
    return digest(["OANDA_PRACTICE", env("OANDA_PRACTICE_ACCOUNT")])


def account_path():
    return "/accounts/" + env("OANDA_PRACTICE_ACCOUNT")


def pair(s):
    return s[:3] + "_" + s[3:]


def lane(venue):
    return "KITE_" + venue if venue != "FX" else "OANDA_PRACTICE"


def throttle(channel, interval):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        stamp = now()
        row = conn.execute("SELECT next_ms FROM market_throttle WHERE channel=?", (channel,)).fetchone()
        if row and row[0] > stamp:
            raise HTTPException(429, "Provider busy. Wait briefly before refreshing.")
        conn.execute("""INSERT INTO market_throttle VALUES(?,?)
                      ON CONFLICT(channel) DO UPDATE SET next_ms=excluded.next_ms""",
                     (channel, stamp + interval))


@asynccontextmanager
async def client(venue, *, streaming=False):
    check(configured(venue), "Provider credentials are unavailable on this server", 503)
    if venue != "FX":
        headers = {"X-Kite-Version": "3",
                   "Authorization": "token " + env("KITE_API_KEY") + ":" + env("KITE_ACCESS_TOKEN")}
        base = KITE
    else:
        headers = {"Authorization": "Bearer " + env("OANDA_PRACTICE_TOKEN")}
        base = STREAM if streaming else PRACTICE
    try:
        async with httpx.AsyncClient(base_url=base, headers=headers, timeout=httpx.Timeout(12, connect=5),
                                     trust_env=False, follow_redirects=False) as connection:
            yield connection
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            raise HTTPException(403, "Check provider credentials and data entitlement") from None
        if code == 429:
            raise HTTPException(429, "Provider rate limit reached") from None
        raise HTTPException(502, "Provider rejected the request") from None
    except (httpx.HTTPError, TimeoutError, UnicodeError, KeyError, IndexError, ValueError,
            TypeError, AttributeError, csv.Error):
        raise HTTPException(502, "Provider unavailable or invalid response") from None


async def invalidate_if_expired(response):
    # A missing quote entitlement must not invalidate an otherwise valid login.
    global _token
    error = bytearray()
    async for chunk in response.aiter_bytes():
        if len(error) + len(chunk) > 8192:
            return
        error.extend(chunk)
    try:
        body = json.loads(error)
    except ValueError:
        return
    auth = "token " + env("KITE_API_KEY") + ":" + env("KITE_ACCESS_TOKEN")
    if (isinstance(body, dict) and body.get("error_type") == "TokenException"
            and response.request.headers.get("Authorization") == auth):
        _token = ""


async def read(connection, path, *, params=None, limit=4_000_000):
    async with asyncio.timeout(18):
        async with connection.stream("GET", path, params=params) as response:
            if response.status_code in (401, 403) and connection.base_url.host == "api.kite.trade":
                await invalidate_if_expired(response)
            response.raise_for_status()
            result = bytearray()
            async for chunk in response.aiter_bytes():
                check(len(result) + len(chunk) <= limit, "Oversized provider response", 502)
                result.extend(chunk)
            return result


async def get(connection, path, params=None):
    body = json.loads(await read(connection, path, params=params), parse_float=Decimal)
    if connection.base_url.host == "api.kite.trade":
        check(body["status"] == "success", "Provider returned an error", 502)
        return body["data"]
    return body


async def universe(connection, venue):
    check(venue in ("NSE", "BSE"), "Expected a cash exchange")
    raw = await read(connection, "/instruments/" + venue, limit=16_000_000)
    return await asyncio.to_thread(parse_instruments, raw, venue)


def parse_instruments(raw, venue):
    from .contracts import valid_symbol
    table = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    matches = {}
    for row in table:
        s = row["tradingsymbol"]
        if (valid_symbol(venue, s) and row["exchange"] == venue and row["segment"] == venue
                and row["instrument_type"] == "EQ" and int(row["lot_size"]) == 1):
            try:
                values = (units(row["instrument_token"], 1), units(row["tick_size"], 100), row["name"])
            except HTTPException:
                continue
            check(s not in matches, "Ambiguous trading symbol in instrument list", 409)
            matches[s] = values
    return matches


async def instruments(connection, wanted, venue="NSE"):
    matches = await universe(connection, venue)
    check(all(s in matches for s in wanted), "Choose listed unit-lot cash instruments")
    return {s: matches[s][:2] for s in wanted}


def normalized(inst, stamp, receipt, bid, ask, last=None, volume=None):
    b, a = (units(x, inst.scale) if x else None for x in (bid, ask))
    if stamp > receipt:
        status = "FUTURE"
    elif receipt - stamp > 10000:
        status = "STALE"
    elif not b or not a or b > a:
        status = "NO_BOOK"
    else:
        status = "OBSERVED"
    return dict(symbol=inst.symbol, observed=stamp, received=receipt, quality=status,
                bid=b, ask=a, last=units(last, inst.scale) if last else None,
                volume=units(volume, 1, zero=True) if volume is not None else None)


def fx_quote(row, receipt):
    name = row["instrument"].replace("_", "")
    inst = Instrument(venue="FX", symbol=name)
    active = row.get("tradeable", row.get("status") == "tradeable") is True
    def first(key):
        return row[key][0]["price"] if active and row.get(key) else None
    return normalized(inst, timestamp(row["time"]), receipt, first("bids"), first("asks"))


def nse_quote(s, row, receipt, venue="NSE"):
    def best(key):
        levels = row.get("depth", {}).get(key, [])
        return levels[0]["price"] if levels and levels[0]["quantity"] > 0 else None
    return normalized(Instrument(venue=venue, symbol=s), timestamp(row["timestamp"], IST),
                      receipt, best("buy"), best("sell"), row.get("last_price"), row.get("volume"))


async def snapshot(connection, selection):
    if selection.venue != "FX":
        await asyncio.to_thread(throttle, "kite-quote", 1050)
        prefix = selection.venue + ":"
        data = await get(connection, "/quote", [("i", prefix + s) for s in selection.symbols])
        receipt = now()
        by_symbol = {s: nse_quote(s, data[prefix + s], receipt, selection.venue)
                     for s in selection.symbols if prefix + s in data and data[prefix + s].get("timestamp")}
    else:
        data = await get(connection, account_path() + "/pricing",
                         {"instruments": ",".join(map(pair, selection.symbols))})
        receipt = now()
        by_symbol = {q["symbol"]: q for q in (fx_quote(p, receipt) for p in data["prices"])}
    return [by_symbol.get(s) or dict(symbol=s, observed=receipt, received=receipt, quality="UNAVAILABLE",
                                     bid=None, ask=None, last=None, volume=None) for s in selection.symbols]


async def updates(selection):
    if selection.venue != "FX":
        from .stream import kite
        async with client(selection.venue) as connection:
            lookup = await instruments(connection, selection.symbols, selection.venue)
            async for batch in kite(connection, selection, lookup):
                yield batch
    else:
        async with client("FX", streaming=True) as connection:
            params = {"instruments": ",".join(map(pair, selection.symbols))}
            async with connection.stream("GET", account_path() + "/pricing/stream", params=params) as stream:
                stream.raise_for_status()
                async for line in stream.aiter_lines():
                    if not line:
                        continue
                    check(len(line) < 65536, "Malformed pricing stream", 502)
                    item = json.loads(line, parse_float=Decimal)
                    if item["type"] == "HEARTBEAT":
                        yield []
                    else:
                        check(item["type"] == "PRICE", "Unexpected pricing message", 502)
                        quote = fx_quote(item, now())
                        check(quote["symbol"] in selection.symbols, "Stream scope changed", 502)
                        yield [quote]
                raise HTTPException(502, "Pricing stream ended")


async def history(spec):
    async with client(spec.venue) as connection:
        return await fetch_history(connection, spec)


async def fetch_history(connection, spec, resolved=None):
    start, end = spec.bounds
    if spec.venue != "FX":
        await asyncio.to_thread(throttle, "kite-history", 500)
        token, _ = resolved or (await instruments(connection, [spec.symbol], spec.venue))[spec.symbol]
        data = await get(connection, f"/instruments/historical/{token}/minute", {
            "from": start.strftime("%Y-%m-%d %H:%M:%S"),
            "to": (end - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"),
        })
        return data["candles"]
    until = min(end, datetime.now(UTC))
    data = await get(connection, "/instruments/" + pair(spec.symbol) + "/candles", {
        "granularity": "M1", "price": "M", "from": start.isoformat(), "to": until.isoformat(),
    })
    check(data["instrument"] == pair(spec.symbol) and data["granularity"] == "M1",
          "Instrument or resolution changed", 502)
    return [[bar["time"], *(bar["mid"][field] for field in "ohlc"), bar["volume"]]
            for bar in data["candles"] if bar["complete"] is True]
