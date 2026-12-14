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
from .contracts import IST, Instrument, check, digest, timestamp, units

KITE = "https://api.kite.trade"
PRACTICE = "https://api-fxpractice.oanda.com/v3"
STREAM = "https://stream-fxpractice.oanda.com/v3"


def now():
    return time_ns() // 1_000_000


def env(key):
    return os.environ.get("TRADEFORGE_" + key, "").strip()


def configured(venue):
    if venue == "NSE":
        return bool(re.fullmatch("[A-Za-z0-9]+", env("KITE_API_KEY")) and env("KITE_ACCESS_TOKEN"))
    return bool(re.fullmatch("[0-9-]{5,50}", env("OANDA_PRACTICE_ACCOUNT")) and env("OANDA_PRACTICE_TOKEN"))


def identity(venue):
    if venue == "NSE":
        return digest([env("KITE_API_KEY"), env("KITE_ACCESS_TOKEN")])
    # Keep unresolved demo submissions fenced through a token rotation.
    return digest(["OANDA_PRACTICE", env("OANDA_PRACTICE_ACCOUNT")])


def account_path():
    return "/accounts/" + env("OANDA_PRACTICE_ACCOUNT")


def pair(s):
    return s[:3] + "_" + s[3:]


def lane(venue):
    return "KITE_NSE" if venue == "NSE" else "OANDA_PRACTICE"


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
    if venue == "NSE":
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


async def read(connection, path, *, params=None, limit=4_000_000):
    async with asyncio.timeout(18):
        async with connection.stream("GET", path, params=params) as response:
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


async def instruments(connection, wanted):
    raw = await read(connection, "/instruments/NSE", limit=12_000_000)
    table = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    matches = {}
    for row in table:
        s = row["tradingsymbol"]
        if (s in wanted and row["exchange"] == "NSE" and row["segment"] == "NSE"
                and row["instrument_type"] == "EQ" and int(row["lot_size"]) == 1):
            check(s not in matches, "Ambiguous instrument", 409)
            matches[s] = (units(row["instrument_token"], 1), units(row["tick_size"], 100))
    check(set(wanted) == matches.keys(), "Select listed NSE cash instruments with unit lot size")
    return matches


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


def nse_quote(s, row, receipt):
    def best(key):
        levels = row.get("depth", {}).get(key, [])
        return levels[0]["price"] if levels and levels[0]["quantity"] > 0 else None
    return normalized(Instrument(venue="NSE", symbol=s), timestamp(row["timestamp"], IST),
                      receipt, best("buy"), best("sell"), row.get("last_price"), row.get("volume"))


async def snapshot(connection, selection):
    if selection.venue == "NSE":
        await asyncio.to_thread(throttle, "kite-quote", 1050)
        data = await get(connection, "/quote", [("i", "NSE:" + s) for s in selection.symbols])
        receipt = now()
        by_symbol = {s: nse_quote(s, data["NSE:" + s], receipt)
                     for s in selection.symbols if "NSE:" + s in data and data["NSE:" + s].get("timestamp")}
    else:
        data = await get(connection, account_path() + "/pricing",
                         {"instruments": ",".join(map(pair, selection.symbols))})
        receipt = now()
        by_symbol = {q["symbol"]: q for q in (fx_quote(p, receipt) for p in data["prices"])}
    return [by_symbol.get(s) or dict(symbol=s, observed=receipt, received=receipt, quality="UNAVAILABLE",
                                     bid=None, ask=None, last=None, volume=None) for s in selection.symbols]


async def updates(selection):
    if selection.venue == "NSE":
        async with client("NSE") as connection:
            await instruments(connection, selection.symbols)
            while True:
                yield await snapshot(connection, selection)
                await asyncio.sleep(2)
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
    start, end = spec.bounds
    async with client(spec.venue) as connection:
        if spec.venue == "NSE":
            await asyncio.to_thread(throttle, "kite-history", 500)
            token, _ = (await instruments(connection, [spec.symbol]))[spec.symbol]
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
