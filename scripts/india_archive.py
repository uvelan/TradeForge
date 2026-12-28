"""Resumable Upstox NSE inventory. A current instrument master is never past membership."""
import argparse
import asyncio
from collections import Counter, deque
from datetime import date, datetime, timedelta
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import time
from urllib.parse import quote

from fastapi import HTTPException

from research_backend.app.markets.calendar import short_cash_session
from scripts import india_upstox as source
from tradeforge.supervisor_lock import exclusive


def universe(rows):
    keys = {row["underlying_key"] for row in rows
            if row["segment"] == "NSE_FO" and row["instrument_type"] == "FUT"
            and not row["underlying_key"].startswith("NSE_INDEX|")}
    assets = {}
    for row in rows:
        if (row["segment"], row["instrument_type"]) != ("NSE_EQ", "EQ") or row["instrument_key"] not in keys:
            continue
        stock = source.sources.Stock(venue="NSE", symbol=row["trading_symbol"], isin=row["isin"])
        if stock.key != row["instrument_key"] or stock.symbol in assets:
            raise ValueError("Ambiguous NSE listing")
        assets[stock.symbol] = stock
    if not assets or {s.key for s in assets.values()} != keys or len(assets) != len(keys):
        raise ValueError("Unmatched NSE futures underlyings")
    return dict(sorted(assets.items()))


def inspect(rows, start, end, unit, quality=None):
    if not isinstance(rows, list) or unit not in ("days", "minutes"):
        raise ValueError("Expected Upstox candles")
    seen, dates, quarantine = set(), set(), set()
    minutes, opening = Counter(), Counter()
    special = set()
    for row in rows:
        if (not isinstance(row, list) or len(row) != 7 or not isinstance(row[0], str)
                or any(type(x) not in (int, float) or not math.isfinite(x) for x in row[1:])):
            raise ValueError("Malformed candle")
        stamp, op, high, low, close, volume, oi = row
        ts = datetime.fromisoformat(stamp)
        day = ts.date()
        if (ts.utcoffset() != timedelta(hours=5, minutes=30) or ts.second or ts.microsecond
                or not start <= day <= end or ts in seen
                or (unit == "days" and (ts.hour or ts.minute))):
            raise ValueError("Duplicate, misaligned or out-of-page candle")
        seen.add(ts)
        if day not in dates and short_cash_session(str(day)):
            special.add(day)
        dates.add(day)
        if unit == "minutes" and quality is not None and day not in special:
            slot = ts.hour * 60 + ts.minute - 555
            if 0 <= slot < 375:
                minutes[day] += 1
                opening[day] += int(slot < 15 and volume > 0)
                quality["zero_volume_minutes"] += int(volume == 0)
            else:
                quality["outside_regular_hours"] += 1
        if (not 0 < low <= min(op, close) <= max(op, close) <= high
                or volume < 0 or int(volume) != volume or oi < 0):
            quarantine.add(str(day))
    if unit == "minutes" and quality is not None:
        # Short sessions retain their raw candles and quarantine checks.
        quality["listing_days_with_bars"] += len(dates)
        quality["special_session_days"] += len(special)
        quality["days_with_375_minutes"] += sum(n == 375 for n in minutes.values())
        quality["days_with_15_positive_opening_minutes"] += sum(n == 15 for n in opening.values())
        quality["regular_grid_gaps"] += 375 * (len(dates) - len(special)) - sum(minutes.values())
    return dict(state="empty" if not rows else "quarantined" if quarantine else "observed",
                bars=len(rows), dates=sorted(map(str, dates)), quarantine=sorted(quarantine))


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(content)
    tmp.replace(path)


async def page(path, stock, a, b, unit, request, quality=None):
    if not path.exists():
        if request is None:
            return dict(state="missing")
        url = f"/v3/historical-candle/{quote(stock.key, safe='')}/{unit}/1/{b}/{a}"
        rows = await request(url)
        inspect(rows, a, b, unit)
        data = dict(key=stock.key, symbol=stock.symbol, start=str(a), end=str(b), candles=rows,
                    unit=unit, retrieved_ms=time.time_ns()//1_000_000)
        packet = dict(data=data, digest=sha256(source.encode(data)).hexdigest())
        atomic(path, gzip.compress(source.encode(packet), compresslevel=3, mtime=0))
    packet = source.read_page(path, stock, a, b)
    data = packet["data"]
    if data.get("unit") != unit or type(data.get("retrieved_ms")) is not int:
        raise ValueError(f"Wrong interval or receipt in {path.name}")
    return dict(inspect(data["candles"], a, b, unit, quality), digest=packet["digest"])


class Requests:
    """One collector per archive. Reserve quota before each HTTP attempt, including retries."""
    def __init__(self, root):
        self.log = root/"requests.log"
        self.times = deque()
        if self.log.exists():
            self.times.extend(float(s) for s in self.log.read_text().splitlines()[-1900:])

    def delay(self, now):
        if not self.times:
            return 0
        if now < self.times[-1]:
            raise ValueError("Collection clock reversed")
        while self.times and self.times[0] <= now - 1801:
            self.times.popleft()
        if not self.times:
            return 0
        return max(0, self.times[-1] + .18 - now,
                   self.times[0] + 1801 - now if len(self.times) >= 1900 else 0)

    async def __call__(self, url):
        for attempt in range(4):
            while wait := self.delay(time.time()):
                await asyncio.sleep(wait)
            now = time.time()
            with self.log.open("a", encoding="ascii") as log:
                print(now, file=log)
            self.times.append(now)
            try:
                return (await source.sources.fetch(url, public=True))["candles"]
            except HTTPException as exc:
                if exc.status_code not in (429, 502, 503) or attempt == 3:
                    raise
                await asyncio.sleep((60 if exc.status_code == 429 else 2) * 2**attempt)


def pin(root, snapshot, start, end):
    raw = snapshot.read_bytes()
    stocks = universe(json.loads(gzip.decompress(raw)))
    record = dict(version=1, sha256=sha256(raw).hexdigest(), start=str(start), end=str(end),
                  listings={s: x.key for s, x in stocks.items()}, venue="NSE", provider="Upstox V3",
                  membership_verified=False, training_allowed=False, order_authority=False)
    path = root/"inventory.json"
    if path.exists():
        if json.loads(path.read_bytes()) != record:
            raise ValueError("Archive identity changed. Use a separate destination.")
    else:
        if any(root.glob("*/**/*.json.gz")):
            raise ValueError("Existing data without an inventory")
        atomic(path, source.encode(record))
    return stocks


def legacy_page(archive, stock, a, b, quality=None):
    # The ten archived controls are read in place. Never copy, repair or relabel them.
    if not archive or source.LISTINGS.get(stock.symbol) != stock.isin:
        return None
    name = f"{stock.symbol}-{a}-{b}.json.gz"
    receipt = archive/"walk-2022"/"dataset"/f"NSE-{a.year}.json"
    manifest = json.loads(receipt.read_bytes())
    if manifest["venue"] != "NSE":
        raise ValueError("Wrong benchmark venue")
    packet = source.read_page(archive/"raw"/"NSE"/name, stock, a, b)
    if packet["digest"] != manifest["receipts"][name]:
        raise ValueError(f"Benchmark receipt mismatch: {name}")
    return dict(inspect(packet["data"]["candles"], a, b, "minutes", quality),
                digest=packet["digest"], benchmark=True)


def compare(day_report, minute_report, a, b):
    expected = {d for d in day_report.get("dates", []) if str(a) <= d <= str(b)}
    actual = set(minute_report.get("dates", []))
    return dict(minute_report, daily_only=sorted(expected - actual), minute_only=sorted(actual - expected))


async def minutes(root, stocks, months, daily, request, benchmark):
    expected = len(stocks) * len(months)
    quality = Counter() if request is None else None
    totals = dict(planned=expected, checked=0, bars=0, reused=0, empty=0, missing=0,
                  quarantined_dates=0, daily_only=0, minute_only=0, training_allowed=False)
    # Cover the first predeclared 90-day decision window and its prior history first.
    months = sorted(months, key=lambda p: not (date(2022, 8, 1) <= p[0] < date(2023, 1, 1)))
    for a, b in months:
        reports = {}
        for symbol, stock in stocks.items():
            report = legacy_page(benchmark, stock, a, b, quality)
            if report is None:
                path = root/"minutes"/stock.isin/f"{a}-{b}.json.gz"
                report = await page(path, stock, a, b, "minutes", request, quality)
            result = compare(daily[symbol], report, a, b)
            reports[symbol] = result
            totals["checked"] += 1
            totals["bars"] += result.get("bars", 0)
            totals["reused"] += result.get("benchmark", False)
            for key in ("empty", "missing"):
                totals[key] += result["state"] == key
            totals["quarantined_dates"] += len(result.get("quarantine", []))
            for key in ("daily_only", "minute_only"):
                totals[key] += len(result[key])
            if totals["checked"] % 25 == 0 or len(reports) == len(stocks):
                print("Minutes", a, totals["checked"], "/", expected, "bars", totals["bars"], flush=True)
                if request:
                    atomic(root/"progress.json", source.encode(totals))
        receipt = root/"reports"/f"{a}.json"
        if receipt.exists() and receipt.read_bytes() != source.encode(reports):
            raise ValueError(f"Monthly receipt mismatch: {a}")
        if not receipt.exists() and request:
            atomic(receipt, source.encode(reports))
        if not receipt.exists():
            raise ValueError(f"Missing monthly receipt: {a}")
    print(json.dumps(totals), flush=True)
    if totals["missing"] or any(r["state"] == "missing" for r in daily.values()):
        raise ValueError("Missing archive pages")
    return totals, quality


async def collect(root, snapshot, start, end, mode, benchmark=None):
    months = list(source.month_pages(start, end))
    if mode == "verify" and not (root/"inventory.json").exists():
        raise ValueError("Missing archive inventory")
    if benchmark and (root.resolve().is_relative_to(benchmark.resolve()) or
                      benchmark.resolve().is_relative_to(root.resolve())):
        raise ValueError("Separate benchmark and output required")
    with exclusive(root, "archive"):
        stocks = pin(root, snapshot, start, end)
        request = None if mode == "verify" else Requests(root)
        daily = {}
        for symbol, stock in stocks.items():
            path = root/"days"/f"{stock.isin}.json.gz"
            daily[symbol] = await page(path, stock, start, end, "days", request)
            if len(daily) % 10 == 0 or len(daily) == len(stocks):
                print("Daily", len(daily), "/", len(stocks), flush=True)
        if request and not (root/"daily.json").exists():
            atomic(root/"daily.json", source.encode(daily))
        if source.encode(daily) != (root/"daily.json").read_bytes():
            raise ValueError("Daily receipt mismatch")
        if mode == "daily":
            return
        totals, quality = await minutes(root, stocks, months, daily, request, benchmark)
        if request:
            atomic(root/"complete.json", source.encode(totals))
        elif source.encode(totals) != (root/"complete.json").read_bytes():
            raise ValueError("Minute totals changed")
        else:
            print(json.dumps(dict(verified=True, regular_grid=quality, training_allowed=False)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("daily", "collect", "verify"))
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--benchmark", type=Path)
    args = parser.parse_args()
    asyncio.run(collect(args.root, args.snapshot, args.start, args.end, args.mode, args.benchmark))


if __name__ == "__main__":
    main()
