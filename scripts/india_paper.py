"""Upstox market data only. No trading SDK, broker orders or shared paper configuration."""
import argparse
import asyncio
from contextlib import closing
from datetime import date, datetime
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
    try:
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or not data:
        raise ValueError("Invalid paper record")
    return data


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


_verified_days = {}


async def regular(venue, day):
    start = opening(day)
    end = start + 375*MINUTE
    try:
        schedule = calendar.schedule(venue, day)
        if schedule is not None:
            return not schedule.closed and calendar.schedule_segments(schedule, day) == [[start, end]]
        # Never use the historical-import weekday fallback to run a live session.
        if _verified_days.get(venue) != day:
            rows = await sources.fetch("/v2/market/timings/" + str(day), public=True)
            hours = [(r["start_time"], r["end_time"]) for r in rows if r["exchange"] == venue]
            if hours != [(start, end)]:
                return False
            _verified_days[venue] = day
        return True
    except (HTTPException, ValueError, TypeError, KeyError):
        return False


def load_book(folder, candidate, day):
    venue = candidate.venue
    path = folder / (venue + "-state.json")
    book = read(path)
    if book is not None:
        if (book["venue"] != venue or book["model"] != candidate.info or book["day"] > str(day)
                or date.fromisoformat(book["day"]).isoformat() != book["day"]
                or not isinstance(book["trades"], list) or not isinstance(book["decisions"], dict)):
            raise ValueError("Ledger does not match this model, day or exchange")
        if book["day"] == str(day) or any(t["closed_ms"] is None for t in book["trades"]):
            return book
        write(folder / (venue + "-" + book["day"] + ".json"), book)
    return ledger.empty(candidate, day)


def publish(folder, model, book, status, quotes, count, now, *, session=False):
    venue = model.venue
    if now < book["updated_ms"]:
        raise ValueError("Clock reversed")
    day = datetime.fromtimestamp(now/1000, IST).date()
    active = status == "NORMAL_OPEN" and session and opening(day) <= now < opening(day)+375*MINUTE
    if book["day"] != str(day):
        status, active = "UNRESOLVED", False
    elif status == "NORMAL_OPEN" and not active:
        status = "OUTSIDE_SESSION"
    good = ledger.advance(book, quotes, now, market_open=active)
    if active and not good:
        status = "WAITING_FOR_QUOTES"
    book["updated_ms"] = now
    write(folder / (venue+"-state.json"), book)
    # A stale or malformed optional replay must never halt a running paper book.
    try:
        replay = read(folder / (venue+"-replay.json"))
        if replay is not None and (replay["model"] != model.info or replay["venue"] != venue
                                   or not isinstance(replay["trades"], list)):
            replay = None
    except (OSError, ValueError, KeyError, TypeError):
        replay = None
    write(folder / (venue+".json"), dict(venue=venue, currency="INR", provider="UPSTOX", paper_only=True,
          order_authority=False, updated_ms=now, status=status, instruments=count, ready=len(good),
          model_sha256=model.sha, live=ledger.project(book, good, now), replay=replay))


async def watch(model, folder):
    venue = model.venue
    last = window = task = None
    try:
        while True:
            providers.load_upstox()
            status, quotes, count = await observe(venue)
            day = datetime.fromtimestamp(providers.now()/1000, IST).date()
            session = status == "NORMAL_OPEN" and await regular(venue, day)
            now = providers.now()
            if datetime.fromtimestamp(now/1000, IST).date() != day:
                continue
            minute = (now-opening(day))//MINUTE - 1
            completed = opening(day)+(minute+1)*MINUTE
            book = load_book(folder, model, day)
            publish(folder, model, book, status, quotes, count, now, session=session)
            if last != status:
                print(venue, day, status, count, flush=True)
                last = status
            eligible = (session and count and minute in range(30,345,5) and now-completed < 45000
                        and book["day"] == str(day) and book["last_scan"] != completed
                        and str(day) > model.through)
            # Slow candle requests must never suspend quote polling or time exits.
            if task is not None and task.done():
                try:
                    inputs = task.result()
                    if eligible and window == completed:
                        ledger.scan(book, model, day, minute, inputs, now)
                        at = providers.now()
                        if now <= at < completed+45000:
                            for decision in ledger.pending_signals(book):
                                decision["at"] = at
                            write(folder / (venue+"-state.json"), book)
                except Exception as exc:
                    print(venue, "signal window skipped:", type(exc).__name__, flush=True)
                task = None
            if eligible and task is None and window != completed:
                window = completed
                task = asyncio.create_task(asyncio.wait_for(load_inputs(day, minute, [venue]), 45))
            near_open = -2 <= minute < 375
            await asyncio.sleep(4 if session else 30 if near_open else 90)
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def supervise(models, venue, folder):
    while True:
        try:
            await watch(Candidate(models, venue), folder)
        except Exception as exc:
            # Never replace an unreadable book or interrupt the other exchange.
            print(venue, "paper paused:", type(exc).__name__, flush=True)
            await asyncio.sleep(30)


async def run_workers(models, folder):
    await asyncio.gather(*(supervise(models, v, folder) for v in VENUES))


async def audit(models, folder):
    providers.load_upstox()
    today = datetime.now(IST).date()
    if providers.now() < opening(today)+375*MINUTE:
        raise ValueError("Use completed sessions only")
    for v in VENUES:
        status, _, count = await observe(v)
        if status == "NORMAL_OPEN" or not count or not await regular(v, today):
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
    ROOT.mkdir(parents=True, exist_ok=True)
    if args.mode == "replay-today":
        models = {v: Candidate(args.models, v) for v in VENUES}
        asyncio.run(audit(models, ROOT))
    else:
        with closing(sqlite3.connect(ROOT/"writer.sqlite3", timeout=0)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            asyncio.run(run_workers(args.models, ROOT))


if __name__ == "__main__":
    main()
