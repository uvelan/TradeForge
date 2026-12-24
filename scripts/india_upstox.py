"""Read-only Upstox V3 monthly candles for the India research model."""
import asyncio
import calendar
from datetime import date, datetime
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException
from research_backend.app.markets import providers, sources
from research_backend.app.markets.contracts import IST

LISTINGS = {
    "BHARTIARTL": "INE397D01024",
    "HDFCBANK": "INE040A01034",
    "ICICIBANK": "INE090A01021",
    "INFY": "INE009A01021",
    "ITC": "INE154A01025",
    "LT": "INE018A01030",
    "MARUTI": "INE585B01010",
    "RELIANCE": "INE002A01018",
    "SBIN": "INE062A01020",
    "TCS": "INE467B01029",
}


def month_pages(start, end):
    if not date(2022, 1, 1) <= start <= end < datetime.now(IST).date():
        raise ValueError("Expected completed historical days since 2022")
    while start <= end:
        last = min(end, start.replace(day=calendar.monthrange(start.year, start.month)[1]))
        yield start, last
        start = date.fromordinal(last.toordinal()+1)


def read_page(path, asset, start, end):
    packet = json.loads(gzip.decompress(path.read_bytes()))
    payload = packet["data"]
    if (packet["digest"] != hashlib.sha256(encode(payload)).hexdigest()
            or (payload["key"], payload["symbol"], payload["start"], payload["end"])
            != (asset.key, asset.symbol, str(start), str(end))):
        raise ValueError(f"Unverified page {path.name}")
    return packet


def encode(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def pages(root, venue, start, end):
    for a, b in month_pages(start, end):
        for symbol, isin in LISTINGS.items():
            asset = sources.Stock(venue=venue, symbol=symbol, isin=isin)
            yield Path(root)/venue/f"{symbol}-{a}-{b}.json.gz", asset, a, b


async def collect(root, start, end):
    providers.load_upstox()
    for venue in ("NSE", "BSE"):
        tasks = list(pages(root, venue, start, end))
        keys = {asset.key: asset.symbol for _, asset, _, _ in tasks}
        quotes = await sources.fetch("/v2/market-quote/quotes", {"instrument_key": ",".join(keys)})
        if len(quotes) != len(keys) or {r["instrument_token"]: r["symbol"] for r in quotes.values()} != keys:
            raise ValueError("Upstox instrument identity mismatch")
        for i, (path, asset, a, b) in enumerate(tasks, 1):
            await fetch_page(path, asset, a, b)
            if i % len(keys) == 0:
                print(venue, b, i, "pages verified", flush=True)


async def fetch_page(path, asset, a, b):
    if path.exists():
        read_page(path, asset, a, b)
        return
    url = f"/v3/historical-candle/{quote(asset.key, safe='')}/minutes/1/{b}/{a}"
    for attempt in range(3):
        await asyncio.sleep(.22 + attempt * 2)
        try:
            rows = (await sources.fetch(url))["candles"]
            break
        except HTTPException as exc:
            if exc.status_code not in (429, 502, 503) or attempt == 2:
                raise
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"No candles for {path.name}")
    data = dict(key=asset.key, symbol=asset.symbol, start=str(a), end=str(b), candles=rows)
    packet = dict(data=data, digest=hashlib.sha256(encode(data)).hexdigest())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(gzip.compress(encode(packet), compresslevel=3))
    read_page(tmp, asset, a, b)
    tmp.replace(path)
