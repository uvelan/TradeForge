"""Upstox market data only. No trading SDK, broker orders or shared paper configuration."""
import argparse
import asyncio
from contextlib import closing
from copy import deepcopy
from datetime import date, datetime
import json
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__":
    sys.modules["MetaTrader5"] = None

from fastapi import HTTPException

from research_backend.app.india_paper import ROOT, validated_replay
from research_backend.app.markets import calendar, providers, sources
from research_backend.app.markets.contracts import IST, digest, timestamp, units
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


def _read_book(path, candidate, day):
    """Validate and normalize a fresh in-memory copy, leaving any legacy bytes intact."""
    book = read(path)
    if book is not None:
        try:
            if (book["venue"] != candidate.venue or book["model"] != candidate.info or book["day"] > str(day)
                    or date.fromisoformat(book["day"]).isoformat() != book["day"]
                    or not isinstance(book["trades"], list) or not isinstance(book["decisions"], dict)
                    or type(book["updated_ms"]) is not int or book["updated_ms"] < 0):
                raise ValueError("Ledger does not match this model, day or exchange")
            ledger.validate(book)
        except (KeyError, TypeError, OverflowError, OSError) as exc:
            raise ValueError("Invalid paper ledger") from exc
    return book


def _verify_carry(book, previous):
    unresolved = [] if previous is None else [
        t for t in previous["trades"] + previous["carry"] if t["realized"] is None]
    if len(unresolved) != len(book["carry"]):
        raise ValueError("Missing or unexpected carried position")
    for original in unresolved:
        # A later valuation can append evidence and set the price, never revise the original exit.
        if (original["closed_ms"] is None or not any(
                all(t[k] == original[k] for k in ("symbol", "signal_ms", "opened_ms", "due_ms", "buy", "closed_ms"))
                and t["evidence"][:len(original["evidence"])] == original["evidence"]
                for t in book["carry"])):
            raise ValueError("Unreconciled previous paper position")


def load_book(folder, candidate, day):
    venue = candidate.venue
    book = _read_book(folder / (venue + "-state.json"), candidate, day)
    archives = sorted(folder.glob(venue+"-????-??-??.json"))
    if book is not None:
        path = folder / (venue + "-" + book["day"] + ".json")
        if archives and archives[-1].name > path.name:
            raise ValueError("Paper archive newer than active state")
        archived = _read_book(path, candidate, day)
        if archived is not None and archived != book:
            raise ValueError("Conflicting paper archive")
        prior = next((p for p in reversed(archives) if p.stem < venue+"-"+book["day"]), None)
        previous = _read_book(prior, candidate, day) if prior else None
        if prior and (not previous or prior.stem != venue+"-"+previous["day"]
                      or previous["updated_ms"] > book["updated_ms"]):
            raise ValueError("Invalid prior paper archive")
        _verify_carry(book, previous)
        if book["day"] == str(day) or any(t["closed_ms"] is None for t in book["trades"]):
            return book
        # The archive can already exist if the process stopped before the next checkpoint.
        if archived is None:
            write(path, book)
        following = ledger.empty(candidate, day)
        following["updated_ms"] = book["updated_ms"]
        following["carry"] = [t for t in book["carry"] + book["trades"] if t["realized"] is None]
        return following
    if archives or (folder / (venue+".json")).exists():
        raise ValueError("Missing paper state with prior records")
    return ledger.empty(candidate, day)


def reconcile(folder, candidate, receipt, verified_sha256, now):
    """Offline only. Supply an independently verified digest of the canonical exit receipt."""
    if not isinstance(receipt, dict) or digest(receipt) != verified_sha256:
        raise ValueError("Unverified receipt")
    with closing(sqlite3.connect(folder/"writer.sqlite3", timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        day = datetime.fromtimestamp(now/1000, IST).date()
        book = load_book(folder, candidate, day)
        # A fully priced resolution may already have rolled out of the active book.
        if not any(t["symbol"] == receipt.get("symbol") and t["opened_ms"] == receipt.get("opened_ms")
                   for t in book["trades"] + book["carry"]):
            for path in folder.glob(candidate.venue+"-????-??-??.json"):
                archive = read(path)
                if (archive and archive["venue"] == candidate.venue and archive["model"] == candidate.info
                        and any(e["sha256"] == verified_sha256 and e["receipt"] == receipt
                                for t in archive["trades"] + archive.get("carry", [])
                                for e in t.get("evidence", []))):
                    return False
            raise ValueError("Unknown paper position")
        if not ledger.resolve(book, receipt, verified_sha256, now):
            return False
        ledger.validate(book)
        write(folder / (candidate.venue+"-state.json"), book)
        return True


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
    checkpoint = deepcopy(book)
    good = ledger.advance(checkpoint, quotes, now, market_open=active)
    if active and not good:
        status = "WAITING_FOR_QUOTES"
    write(folder / (venue+"-state.json"), checkpoint)
    book.update(checkpoint)
    # A stale or malformed optional replay must never halt a running paper book.
    try:
        replay = validated_replay(read(folder / (venue+"-replay.json")), venue, model.info)
    except Exception:
        replay = None
    try:
        write(folder / (venue+".json"), dict(venue=venue, currency="INR", provider="UPSTOX", paper_only=True,
              order_authority=False, updated_ms=now, status=status, instruments=count, ready=len(good),
              model_sha256=model.sha, live=ledger.project(book, good, now), replay=replay))
    except Exception as exc:
        print(venue, "paper dashboard unavailable:", type(exc).__name__, flush=True)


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
