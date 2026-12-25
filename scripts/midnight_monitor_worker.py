"""Catch up the paper research pipeline. Network collection requires explicit --capture."""
import argparse
from datetime import date, datetime, UTC
from pathlib import Path
import time

from research_backend.app.midnight_history import HISTORY
from research_backend.app.midnight_market import stamp
from scripts.midnight_continuation import prospective
from scripts.midnight_forward_capture import acquire
from scripts.midnight_learning import FEEDS, require
from scripts.midnight_paper import portfolio
from scripts.midnight_monitor import checked, inputs, study_root, synchronize
from scripts.midnight_prospective import evaluate, next_day
from scripts.midnight_regime import advance


def process(root, roots, capture=False, existing_continuation=False):
    doc = checked(root, roots)
    source, continuation, regime = roots
    status = {}
    for broker in FEEDS:
        try:
            day, _ = next_day(source / "prospective" / broker, doc["sources"][0])
            if capture and time.time() >= stamp(day, 5) + 300:
                folder = source / "captures" / broker / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
                archive = acquire(broker, day, folder)
                require(next_day(source / "prospective" / broker, doc["sources"][0])[0] == day,
                        "Capture already recorded by another worker")
                evaluate(source, broker, archive, HISTORY / broker / "calendar.json")
            status[broker] = "Waiting for verified inputs"
        except Exception as exc:
            # One unavailable provider must not suppress an already published peer day.
            status[broker] = f"Capture unavailable ({type(exc).__name__})"
        for i, scorer in ((1, prospective), (2, advance)):
            if i == 1 and existing_continuation:
                continue
            try:
                folder = roots[i] / "prospective" / broker
                while True:
                    day, _ = next_day(folder, doc["sources"][i])
                    if not (source / "prospective" / broker / f"{day}.json").exists():
                        break
                    if scorer(roots[i], broker, source) != "scored":
                        break
            except Exception as exc:
                status[broker] = f"Phase {6+i} verification failed ({type(exc).__name__})"
    for broker in FEEDS:
        try:
            synchronize(root, roots, doc, broker)
            portfolio(root, roots, broker, "prospective", publish=True)
            day, _ = next_day(root / "prospective" / broker, doc)
            print(broker, "next paper day", day, status[broker], flush=True)
        except Exception as exc:
            status[broker] = f"Paper verification failed ({type(exc).__name__})"
            print(broker, status[broker], flush=True)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=study_root())
    parser.add_argument("--capture", action="store_true", help="Fetch the next due broker day per feed")
    parser.add_argument("--follow-existing", action="store_true", help="Leave first-session capture and continuation to running workers")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true", help="Poll while this process runs")
    mode.add_argument("--first-session", action="store_true", help="Wait for the existing one-shot capture")
    args = parser.parse_args()
    roots = inputs()
    doc = checked(args.root, roots)
    if args.first_session:
        require(not args.capture, "The first-session worker only reads existing captures")
        due = stamp(date.fromisoformat(doc["first_session"]), 5) + 300
        require(0 < due - time.time() <= 86400, "Outside first-session window")
        print("Waiting for verified captures at", datetime.fromtimestamp(due, UTC), flush=True)
        while time.time() < due:
            time.sleep(max(0, min(60, due - time.time())))
    while True:
        # During the scheduled first capture another Phase 7 scorer owns the receipt.
        first_due = stamp(date.fromisoformat(doc["sources"][1]["first_session"]), 5) + 300
        defer_continuation = args.first_session or (args.follow_existing and time.time() < first_due + 1800)
        status = process(args.root, roots, args.capture and not defer_continuation, defer_continuation)
        failed = any("failed" in value or "unavailable" in value for value in status.values())
        if args.first_session:
            if not failed and all(str(next_day(args.root / "prospective" / b, doc)[0]) > doc["first_session"] for b in FEEDS):
                break
            if time.time() >= due + 1800:
                raise SystemExit(1 if failed else 0)
        elif not args.watch:
            raise SystemExit(1 if failed else 0)
        time.sleep(30 if args.first_session else (3600 if args.capture else 300))
