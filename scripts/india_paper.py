"""Upstox market data only. No trading SDK, broker orders or shared paper configuration."""
import argparse
import asyncio
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__":
    sys.modules["MetaTrader5"] = None

from fastapi import HTTPException

from research_backend.app.india_paper import ROOT
from research_backend.app.markets import calendar, providers, sources
from research_backend.app.markets.contracts import IST, timestamp, units
from scripts import india_book as ledger
from scripts.india_signals import Candidate, MINUTE, VENUES, assets, load_inputs, opening


def write(path, data):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")), encoding="utf8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_bytes()) if path.exists() else None


def parse_quotes(venue, data):
    expected = {a.key: a.symbol for a in assets(venue)}
    if len(data) != len(expected) or {r["instrument_token"]: r["symbol"] for r in data.values()} != expected:
        raise ValueError("Listing identity mismatch")
    quotes = {}
    for row in data.values():
        try:
            buy, sell = row["depth"]["buy"][0], row["depth"]["sell"][0]
            if buy["quantity"] <= 0 or sell["quantity"] <= 0:
                continue
            quotes[row["symbol"]] = dict(symbol=row["symbol"], venue=venue, observed=timestamp(row["timestamp"]),
                                         trade_ms=int(row["last_trade_time"]), bid=units(buy["price"], 100),
                                         ask=units(sell["price"], 100))
        except (HTTPException, IndexError, KeyError, TypeError, ValueError):
            continue
    return quotes


async def observe(venue):
    try:
        state = await sources.fetch("/v2/market/status/" + venue)
        if state["exchange"] != venue:
            raise ValueError("Exchange mismatch")
        data = await sources.fetch("/v2/market-quote/quotes",
                                   {"instrument_key": ",".join(a.key for a in assets(venue))})
        quotes = parse_quotes(venue, data)
        # Provider clocks can lead local receipt slightly. Never adjust the supplied time.
        lead = max((q["observed"]-providers.now() for q in quotes.values()), default=0)
        if 0 < lead <= 1000:
            await asyncio.sleep(lead/1000 + .01)
        status = state["status"]
        if status == "NORMAL_OPEN":
            observed = datetime.fromtimestamp(state["last_updated"]/1000, IST)
            if observed.date() != datetime.now(IST).date() or observed > datetime.now(IST):
                raise ValueError("Stale exchange session")
        return status, quotes, len(data)
    except HTTPException as e:
        return ("AUTH_REQUIRED" if e.status_code in (401, 403, 503) else "UNAVAILABLE"), {}, 0
    except (ValueError, KeyError, TypeError, AttributeError):
        return "INVALID_FEED", {}, 0


def regular(venue, day):
    start = opening(day)
    try:
        return any(a <= start and b >= start + 360*MINUTE for a,b in calendar.segments(venue, day))
    except HTTPException:
        return False


def load_book(folder, candidate, day):
    venue = candidate.venue
    path = folder / (venue + "-state.json")
    book = read(path)
    if book:
        if book["venue"] != venue or book["model"] != candidate.info or book["day"] > str(day):
            raise ValueError("Ledger does not match this model, day or exchange")
        if book["day"] == str(day) or any(t["closed_ms"] is None for t in book["trades"]):
            return book
        write(folder / (venue + "-" + book["day"] + ".json"), book)
    return ledger.empty(candidate, day)


def publish(folder, model, book, status, quotes, count, now):
    venue = model.venue
    if now < book["updated_ms"]:
        raise ValueError("Clock reversed")
    day = datetime.fromtimestamp(now/1000, IST).date()
    active = status == "NORMAL_OPEN" and regular(venue, day) and opening(day) <= now < opening(day)+375*MINUTE
    if book["day"] != str(day):
        status, active = "UNRESOLVED", False
    elif status == "NORMAL_OPEN" and not active:
        status = "OUTSIDE_SESSION"
    good = ledger.advance(book, quotes, now, market_open=active)
    if active and not good:
        status = "WAITING_FOR_QUOTES"
    book["updated_ms"] = now
    write(folder / (venue+"-state.json"), book)
    replay = read(folder / (venue+"-replay.json"))
    if replay and (replay["model"] != model.info or replay["venue"] != venue):
        raise ValueError("Wrong replay")
    write(folder / (venue+".json"), dict(venue=venue, currency="INR", provider="UPSTOX", paper_only=True,
          order_authority=False, updated_ms=now, status=status, instruments=count, ready=len(good),
          model_sha256=model.sha, live=ledger.project(book, good, now), replay=replay))


async def watch(models, folder):
    last = {}
    while True:
        providers.load_upstox()
        now = providers.now()
        day = datetime.fromtimestamp(now/1000, IST).date()
        minute = (now-opening(day))//MINUTE - 1
        results = await asyncio.gather(*(observe(v) for v in VENUES))
        active = []
        for venue, (status, quotes, count) in zip(VENUES, results):
            model = models[venue]
            book = load_book(folder, model, day)
            publish(folder, model, book, status, quotes, count, providers.now())
            if last.get(venue) != status:
                print(venue, day, status, count, flush=True)
                last[venue] = status
            if (status == "NORMAL_OPEN" and count and minute in range(30,345,5)
                    and book["day"] == str(day) and book["last_scan"] != opening(day)+(minute+1)*MINUTE
                    and regular(venue, day) and str(day) > model.through):
                active.append(venue)
        if active:
            inputs = await load_inputs(day, minute, active)
            for venue in active:
                model = models[venue]
                book = load_book(folder, model, day)
                ledger.scan(book, model, day, minute, inputs, providers.now())
                # All admissions require a new quote and print after inference completed.
                for d in ledger.pending_signals(book):
                    d["at"] = providers.now()
                write(folder / (venue+"-state.json"), book)
        near_open = -2 <= minute < 375 and day.weekday() < 5
        await asyncio.sleep(4 if near_open and any(x[0]=="NORMAL_OPEN" for x in results) else 30 if near_open else 90)


async def supervise(models, folder):
    while True:
        try:
            await watch(models, folder)
        except Exception as exc:
            # Keep the last ledger intact. Never replace an unreadable book with a blank one.
            print("India paper paused:", type(exc).__name__, flush=True)
            await asyncio.sleep(30)


async def audit(models, folder):
    providers.load_upstox()
    today = datetime.now(IST).date()
    if providers.now() < opening(today)+375*MINUTE:
        raise ValueError("Use completed sessions only")
    for v in VENUES:
        status, _, count = await observe(v)
        if status == "NORMAL_OPEN" or not count or not regular(v, today):
            raise ValueError(f"{v} session or source unavailable")
    inputs = await load_inputs(today, 359, VENUES)
    for v, model in models.items():
        data = ledger.replay(model, today, inputs)
        write(folder / (v+"-replay.json"), dict(data, venue=v))
        print(v, data["day"], data["scored"], "scores", len(data["trades"]), "replay trades",
              data["realized"], "net paise", data["blocked"], "skipped")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("watch", "replay-today"))
    parser.add_argument("models", type=Path)
    args = parser.parse_args()
    models = {v: Candidate(args.models, v) for v in VENUES}
    ROOT.mkdir(parents=True, exist_ok=True)
    if args.mode == "replay-today":
        asyncio.run(audit(models, ROOT))
    else:
        with closing(sqlite3.connect(ROOT/"writer.sqlite3", timeout=0)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            asyncio.run(supervise(models, ROOT))


if __name__ == "__main__":
    main()
