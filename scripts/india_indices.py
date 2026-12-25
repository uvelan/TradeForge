"""Shared time-aligned Upstox index evidence for Indian cash research."""
import asyncio
from datetime import datetime
from typing import NamedTuple

import numpy as np

from research_backend.app.agent_participation import SECTORS
from research_backend.app.markets.contracts import IST
from scripts import india_upstox as source


class Index(NamedTuple):
    symbol: str

    @property
    def key(self):
        return "NSE_INDEX|" + self.symbol


BROAD = "Nifty 50"
MAPPING = {s: SECTORS[s][1].replace("Infrastructure", "Infra") for s in source.LISTINGS}
NAMES = sorted({BROAD, *MAPPING.values()})


def pages(root, start, end):
    for a, b in source.month_pages(start, end):
        for name in NAMES:
            path = root/"indices"/f"{name.replace(' ', '-')}-{a}-{b}.json.gz"
            yield path, Index(name), a, b


async def collect(root, start, end):
    source.providers.load_upstox()
    keys = {Index(n).key for n in NAMES}
    quotes = await source.sources.fetch("/v2/market-quote/quotes", {"instrument_key": ",".join(sorted(keys))})
    if len(quotes) != len(keys) or {r["instrument_token"] for r in quotes.values()} != keys:
        raise ValueError("Index identity mismatch")
    jobs = list(pages(root, start, end))
    for i in range(0, len(jobs), 2):
        await asyncio.gather(*(source.fetch_page(*job) for job in jobs[i:i+2]))
        if i % 70 == 0:
            print("Index pages", i, "of", len(jobs), flush=True)


def read_indices(root, start, end):
    """Use exchange-local minute starts. Index volume need not exist."""
    context, receipts = {}, {}
    for path, asset, a, b in pages(root, start, end):
        packet = source.read_page(path, asset, a, b)
        receipts[path.name] = packet["digest"]
        for row in packet["data"]["candles"]:
            stamp = datetime.fromisoformat(row[0])
            if stamp.tzinfo is None or stamp.second or stamp.microsecond:
                raise ValueError(f"Unzoned or misaligned index minute in {path.name}")
            stamp = stamp.astimezone(IST)
            day = stamp.date()
            if not a <= day <= b:
                raise ValueError(f"Index outside page {path.name}")
            m = stamp.hour * 60 + stamp.minute - 555
            if not 0 <= m < 360:
                continue
            key = (asset.symbol, day)
            if key not in context:
                context[key] = np.full(360, np.nan)
            price = float(row[4])
            if (not np.isnan(context[key][m]) or not np.isfinite(price)
                    or not 0 < float(row[3]) <= price <= float(row[2])):
                raise ValueError(f"Invalid or duplicate index quote {path.name}")
            context[key][m] = price
    return context, receipts
