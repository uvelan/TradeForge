"""Read-only quote monitoring. Never substitutes a broker capture or execution feed."""
import asyncio
import json
import re
from decimal import Decimal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator

from .. import market
from . import kite, providers, sources, yahoo_reference
from .contracts import Instrument, Selection, check, timestamp

router = APIRouter()
FX = ("MT5", "Swissquote")
INDIA = ("Kite", "Upstox")


class Monitor(Instrument):
    priority: list[str] = Field(min_length=2, max_length=2)
    threshold: float = Field(default=1, gt=0, le=10000, allow_inf_nan=False)
    yahoo_fallback: bool = True
    broker_symbol: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def scope(self):
        if set(self.priority) != set(FX if self.venue == "FX" else INDIA):
            raise ValueError("Choose both providers for the selected market")
        if self.broker_symbol and (self.venue != "FX" or not re.fullmatch(
                re.escape(self.symbol) + r"(?:[._-][A-Z0-9]+)?", self.broker_symbol, re.I)):
            raise ValueError("Mismatched broker instrument")
        return self


async def swissquote(req):
    symbol = req.symbol
    await asyncio.to_thread(providers.throttle, "swissquote."+symbol, 2000)
    async with httpx.AsyncClient(base_url="https://forex-data-feed.swissquote.com",
                                 timeout=4, trust_env=False, follow_redirects=False) as client:
        payload = await providers.read(client, "/public-quotes/bboquotes/instrument/"
                                       + symbol[:3] + "/" + symbol[3:], limit=65536)
    rows = json.loads(payload, parse_float=Decimal)
    [(stamp, level)] = [(r["ts"], level) for r in rows
                        if r["topo"]["platform"] == "AT" and r["topo"]["server"] == "AT"
                        for level in r["spreadProfilePrices"] if level["spreadProfile"] == "standard"]
    return providers.normalized(req, stamp, providers.now(), level["bid"], level["ask"])


async def upstox(req):
    sources.token()
    await asyncio.to_thread(providers.throttle, "upstox.monitor", 1000)
    rows = await sources.fetch("/v2/instruments/search", dict(
        query=req.symbol, exchanges=req.venue, segments="EQ", records=20))
    [asset] = [sources.Stock(venue=req.venue, symbol=req.symbol, isin=r["isin"]) for r in rows
               if r["exchange"] == req.venue and r["segment"] == req.venue+"_EQ"
               and r["trading_symbol"] == req.symbol and r["instrument_type"] == "EQ"
               and r["instrument_key"] == req.venue+"_EQ|"+r["isin"]]
    [result] = await sources.market_quotes([asset])
    return result


async def read_quote(req, name):
    if name == "MT5":
        symbol = req.broker_symbol or req.symbol
        check((await asyncio.to_thread(market.mt5_connection))["connected"], "MT5 offline", 503)
        tick = await asyncio.to_thread(market.mt5_quote, symbol)
        check(tick["symbol"] == symbol and tick["source"] == "MT5" and not tick["synthetic"],
              "Unexpected MT5 quote", 502)
        return providers.normalized(req, timestamp(tick["as_of"]), providers.now(), tick["bid"], tick["ask"])
    if name == "Swissquote":
        return await swissquote(req)
    if name == "Upstox":
        return await upstox(req)
    async with providers.client(req.venue) as client:
        [result] = await providers.snapshot(client, Selection(venue=req.venue, symbols=[req.symbol]))
    return result


async def probe(req, name):
    try:
        async with asyncio.timeout(6):
            quote = await read_quote(req, name)
        check(quote["symbol"] == req.symbol and type(quote["observed"]) is int,
              "Invalid quote identity or timestamp", 502)
        return dict(quote, provider=name)
    except HTTPException as exc:
        status = {403:"Access denied", 429:"Rate limited", 503:"Not connected"}.get(exc.status_code, "Unavailable")
    except (TimeoutError, httpx.TimeoutException):
        status = "Timed out"
    except (RuntimeError, OSError, httpx.HTTPError, ValueError, KeyError, IndexError,
            TypeError, AttributeError, ArithmeticError):
        status = "Unavailable"
    return dict(provider=name, quality=status)


@router.post("/monitor")
async def monitor(req: Monitor, request: Request):
    # A session can rotate while either provider is still in flight.
    connection = kite.status(request) if req.venue != "FX" else None
    upstox_token = providers.env("UPSTOX_ACCESS_TOKEN") if connection else None

    async def allowed(name):
        if name == "Kite" and connection["venues"].get(req.venue) in ("disabled", "denied"):
            return dict(provider=name, quality="Access denied")
        return await probe(req, name)

    results = await asyncio.gather(*(allowed(name) for name in req.priority))
    if connection:
        if upstox_token != providers.env("UPSTOX_ACCESS_TOKEN"):
            results[req.priority.index("Upstox")] = dict(provider="Upstox", quality="Session changed")
        current = kite.status(request)
        if current["connection"] != connection["connection"] or current["venues"].get(req.venue) in ("disabled","denied"):
            results[req.priority.index("Kite")] = dict(provider="Kite", quality="Session changed"
                if current["connection"] != connection["connection"] else "Access denied")
    now = providers.now()
    fresh = []
    for row in results:
        if "observed" not in row:
            continue
        age = now - row["observed"]
        bid, ask = row["bid"], row["ask"]
        if row["quality"] == "UNAVAILABLE":
            continue
        if age < -5000 or age > 10000:
            row["quality"] = "Future timestamp" if age < 0 else "Stale"
        elif not bid or not ask or not 0 < bid <= ask:
            row["quality"] = "Invalid book"
        else:
            row.update(quality="Fresh", midpoint=(bid+ask)/2)
            fresh.append(row)
    gap = None
    if len(fresh) == 2:
        first, other = fresh
        if abs(first["observed"] - other["observed"]) <= 5000:
            delta = abs(first["midpoint"] - other["midpoint"])
            gap = delta / 10 if req.venue == "FX" else delta / first["midpoint"] * 10000
    # Only the broker list may supply a selected book or a midpoint alert.
    reference = None
    if connection and req.yahoo_fallback and not fresh:
        state = request.app.state
        if not hasattr(state,"india_yahoo"):
            state.india_yahoo = yahoo_reference.Cache()
        reference = await state.india_yahoo.reference(req)
        now = providers.now()
    return dict(venue=req.venue, symbol=req.symbol, server_ms=now, providers=results, reference=reference,
                selected=fresh[0]["provider"] if fresh else None, gap=gap,
                unit="pips" if req.venue == "FX" else "bps",
                alert=gap is not None and gap > req.threshold)
