"""Post-close collection, paper synchronization and incremental research. No live orders."""
import argparse
from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError

from research_backend.app.config import STORAGE_ROOT
from research_backend.app.midnight_history import HISTORY, comparison_feed
from research_backend.app.midnight_market import NY, stamp
from scripts.midnight_forward_capture import acquire
from scripts.midnight_learning import FEEDS, require
from scripts.midnight_liquidity import read_quotes
from scripts.midnight_monitor import PAIRS, checked, digest, inputs, study_root
from scripts.midnight_monitor_worker import process
from scripts.midnight_paper import identity, publication_lock
from scripts.midnight_prospective import evaluate, next_day
from scripts.midnight_rejection_audit import audit
from scripts.midnight_research_cache import atomic_write

REPORTS = STORAGE_ROOT / "runtime/midnight-rejection-audit"
EMPTY_PARTITION = {
    "brokers-mt5": "No MT5 ticks on this UTC date",
    "exness": "No ticks in monthly source on this UTC date",
    "dukascopy": "No ticks in source",
}
PUBLIC_REASONS = {
    "Dukascopy mirror has not published this month",
    "Exness has not published this session",
    "Session not published yet",
    "Missing current session",
}


def provider_delay(exc):
    """A retryable publication delay must not conceal storage or integrity errors."""
    if isinstance(exc, HTTPError):
        return exc.code in (404, 408, 429) or 500 <= exc.code < 600
    return (isinstance(exc, (ConnectionError, TimeoutError, TimeoutExpired, URLError))
            or (isinstance(exc, ValueError) and str(exc) in PUBLIC_REASONS))


def last_due(now):
    day = now.astimezone(NY).date()
    if now.timestamp() < stamp(day, 5) + 300:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def check_capture(folder, broker, day):
    archive = json.loads((folder / "manifest.json").read_bytes())
    require(comparison_feed(archive) == FEEDS[broker] and archive["basis"] == "bid/ask integer 1e-5",
            "Wrong capture feed or units")
    if broker == "brokers-mt5":
        require(archive["broker_clock"] == "Europe/Helsinki", "Unexpected MT5 clock")
    parts = {(p["symbol"], p["day"]): p for p in archive["partitions"]}
    require(len(parts) == len(archive["partitions"]), "Duplicate capture day")
    # Exporters also record validation and provider failures under "error".
    # Inspect both pairs before classifying an empty decision day as retryable.
    for part in parts.values():
        if "error" in part:
            require(part["error"] == EMPTY_PARTITION[broker], "Invalid capture partition")
    for symbol in PAIRS:
        current = day
        for _ in range(21):
            part = parts.get((symbol, str(current)))
            require(part is not None, "Missing capture or warmup")
            # A documented empty warmup date stays missing for the frozen gates.
            # Never infer prices, or accept an empty decision day.
            if current == day:
                require("error" not in part, "Missing current session")
            if "error" not in part:
                quotes = read_quotes(folder, part)
                start = int(datetime.combine(current, datetime.min.time(), UTC).timestamp()) * 1000
                require(start <= quotes[0, 0] <= quotes[-1, 0] < start + 86400000,
                        "Wrong UTC partition")
                if current == day:
                    require(quotes[0, 0] <= (stamp(day) + 60)*1000 and
                            quotes[-1, 0] >= (stamp(day, 5) + 60)*1000, "Session not published yet")
            current -= timedelta(days=1)
            while current.weekday() >= 5:
                current -= timedelta(days=1)


def _stage_capture(source, broker, day):
    """Retain a verified download without publishing a score or changing the chain."""
    target = source / "captures" / broker / f"daily-{day}"
    require(day.weekday() < 5 and day <= last_due(datetime.now(UTC)), "Capture not due")
    if target.exists():
        require(not target.is_symlink() and not (target / "ticks").is_symlink(), "Invalid staged archive")
        # Only a validated download can be promoted to this path. A failure
        # here means local damage, even if the symptom resembles a late feed.
        try:
            check_capture(target / "ticks", broker, day)
        except ValueError as exc:
            raise ValueError("Invalid retained capture") from exc
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="pending-", dir=source) as staging:
            bundle = Path(staging) / "bundle"
            archive = acquire(broker, day, bundle)
            check_capture(archive, broker, day)
            bundle.rename(target)
    return target


def capture_one(source, study, broker, day):
    receipts = source / "prospective" / broker
    require(next_day(receipts, study)[0] == day, "Capture not due or already recorded")
    target = _stage_capture(source, broker, day)
    require(next_day(receipts, study)[0] == day, "Another capture was published")
    evaluate(source, broker, target / "ticks", HISTORY / broker / "calendar.json")
    require(next_day(receipts, study)[0] > day, "No receipt after evaluation")


def collect(source, study, through, state, now, enabled):
    """At most one download per feed per poll. Only score consecutive sessions."""
    result = {}
    for broker in FEEDS:
        previous = state.get(broker, {})
        info = result[broker] = {}
        try:
            day, _ = next_day(source / "prospective" / broker, study)
            info.update(day=str(day), due=stamp(day, 5) + 300)
            if (previous.get("state") == "pending" and previous.get("day") == str(day)
                    and (not enabled or now < previous.get("retry_at", 0))):
                result[broker] = previous
                continue
            if not enabled or day > through:
                info["state"] = "waiting" if enabled else "offline"
                continue
            # An empty weekday can block the frozen chain indefinitely. Save the
            # latest completed session once, then resume retries of the original gap.
            if (day < through and previous.get("state") == "pending"
                    and previous.get("day") == str(day) and previous.get("reason") == "Missing current session"
                    and "staging_day" not in previous and "staged_unscored" not in previous
                    and not (source / "captures" / broker / f"daily-{through}").exists()):
                info["staging_day"] = str(through)
                _stage_capture(source, broker, through)
                del info["staging_day"]
                info.update(previous, staged_unscored=str(through))
                continue
            capture_one(source, study, broker, day)
            info["state"] = "captured"
        except Exception as exc:
            # Do not persist broker exception strings, URLs or account details.
            if "day" not in info or not provider_delay(exc):
                info.update(state="verification_failed", error=type(exc).__name__)
                continue
            attempts = previous.get("attempts", 0) if previous.get("day") == info.get("day") else 0
            delay = min(21600, 900 * 2**min(attempts, 5))
            info.update(state="pending", error=type(exc).__name__, attempts=attempts+1, retry_at=now+delay)
            if str(exc) in PUBLIC_REASONS:
                info["reason"] = str(exc)
    return result


def cycle(*, capture=False, cache_dir=None, workers=1):
    from research_backend.app import db, job_ownership
    if not Path(db.DATABASE).is_file():
        return {"state": "stopped", "reason": "Research database unavailable, ownership unknown"}
    with job_ownership.handoff("MIDNIGHT"):
        with db.transaction() as conn:
            if not job_ownership.legacy(conn, "MIDNIGHT", "FX"):
                return {"state": "stopped", "reason": "Local review owns Midnight"}
        return _legacy_cycle(capture=capture, cache_dir=cache_dir, workers=workers)


def _legacy_cycle(*, capture, cache_dir, workers):
    root, roots = study_root(), inputs()
    REPORTS.mkdir(parents=True, exist_ok=True)
    status = REPORTS / "daily.json"
    # Independent of the paper publication lock so the emergency stop stays responsive.
    with publication_lock(REPORTS):
        now = datetime.now(UTC)
        through = last_due(now)
        stop = root / "paper/STOP.json"
        current = dict(updated=now.isoformat(), through=str(through), capture=capture, state="running")
        try:
            if stop.exists():
                current["state"] = "stopped"
                return current
            doc = checked(root, roots)
            paper = json.loads((root / "paper/registration.json").read_bytes())
            paper.pop("registered")
            require(paper == identity(root), "Changed paper registration")
            current["registration"] = digest(root / "registration.json")
            previous = json.loads(status.read_bytes()) if status.exists() else {}
            retry = previous.get("feeds", {}) if previous.get("registration") == current["registration"] else {}
            atomic_write(status, dict(current, feeds=retry))
            current["feeds"] = collect(roots[0], doc["sources"][0], through, retry, now.timestamp(), capture)
            if stop.exists():
                current["state"] = "stopped"
                return current
            if any(f["state"] == "verification_failed" for f in current["feeds"].values()):
                current["state"] = "verification_failed"
                return current
            atomic_write(status, current)
            current["monitor"] = process(root, roots)
            if any("failed" in value or "unavailable" in value for value in current["monitor"].values()):
                current["state"] = "verification_failed"
                return current
            if stop.exists():
                current["state"] = "stopped"
                return current
            if through >= date.fromisoformat(doc["first_session"]):
                stats = {}
                started = time.perf_counter()
                result = audit(through, workers=workers, cache_dir=cache_dir, stats=stats)
                report = REPORTS / f"{through}.reach.json"
                with publication_lock(root / "paper"):
                    if stop.exists():
                        current["state"] = "stopped"
                        return current
                    atomic_write(report, result)
                    current.update(report=report.name, sha256=digest(report), observations=result["observations"],
                                   unavailable=result["unavailable"], cache=stats,
                                   seconds=round(time.perf_counter()-started, 3))
            if stop.exists():
                current["state"] = "stopped"
            elif current.get("unavailable") or any(f["state"] == "pending" for f in current["feeds"].values()):
                current["state"] = "pending"
            else:
                current["state"] = "current"
        except Exception as exc:
            current.update(state="failed", error=type(exc).__name__)
            raise
        finally:
            atomic_write(status, current)
        return current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--capture", action="store_true", help="Fetch missing post-close data")
    parser.add_argument("--watch", action="store_true", help="Repeat every 15 minutes while running")
    args = parser.parse_args()
    while True:
        try:
            result = cycle(capture=args.capture, cache_dir=args.cache_dir, workers=args.workers)
            print(json.dumps(result), flush=True)
            if result["state"] == "stopped":
                break
            if not args.watch:
                raise SystemExit(int(result["state"] == "verification_failed"))
        except Exception as exc:
            if not args.watch:
                raise
            print(datetime.now(UTC).isoformat(), "Poll failed", type(exc).__name__, flush=True)
        time.sleep(900)
