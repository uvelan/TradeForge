"""Freeze portfolio limits, publish verified paper decisions and latch an emergency stop."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, UTC
import os
from hashlib import sha256
import json
from pathlib import Path

from research_backend.app import midnight_portfolio
from research_backend.app.midnight_market import stamp
from scripts import midnight_monitor as study
from scripts.midnight_learning import FEEDS, canonical, require


def identity(root):
    return dict(monitor=study.digest(root / "registration.json"),
                policy=study.digest(Path(midnight_portfolio.__file__)),
                code=study.digest(Path(__file__)), live_execution=False)


def register(root, roots):
    doc = study.checked(root, roots)
    now = datetime.now(UTC)
    require(now.timestamp() < stamp(date.fromisoformat(doc["first_session"])),
            "Register a new monitor before the first session")
    study.publish(root / "paper/registration.json", dict(**identity(root), registered=now.isoformat()))


@contextmanager
def publication_lock(folder):
    """Serialize the last stop check and the file link across CLI processes."""
    with (folder / ".publication.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield  # Closing the handle releases the lock, including on process failure.


def stop(root):
    # One-way. A fresh pre-registration is needed to resume.
    with publication_lock(root / "paper"):
        study.publish(root / "paper/STOP.json", dict(stopped=datetime.now(UTC).isoformat()))


def portfolio(root, roots, broker, scope, *, publish=False):
    folder = root / "paper"
    receipt = json.loads((folder / "registration.json").read_bytes())
    registered = receipt.pop("registered")
    require(receipt == identity(root), "Paper policy or monitor changed")
    reports = {p: study.performance(root, roots, broker, p, scope) for p in study.PAIRS}
    require(datetime.fromisoformat(registered).timestamp() <
            stamp(date.fromisoformat(reports["GBPUSD"]["first_session"])), "Late paper registration")
    if scope == "historical":
        return midnight_portfolio.book(reports)
    directory = folder / broker
    previous = study.digest(folder / "registration.json")
    dates = sorted((root / "prospective" / broker).glob("*.json"))
    require(all(r["sessions"] == len(dates) and r["last"] == (dates[-1].stem if dates else None)
                for r in reports.values()), "Monitor changed during snapshot. Retry sync.")
    existing = sorted(directory.glob("*.json"))
    require([p.name for p in existing] == [p.name for p in dates[:len(existing)]],
            "Missing paper history")
    last = None
    for day in dates:
        target = directory / day.name
        if not target.exists() and (not publish or (folder / "STOP.json").exists()):
            break
        snapshot = {k: dict(v, ledger=[t for t in v["ledger"] if t["day"] <= day.stem])
                    for k, v in reports.items()}
        result = midnight_portfolio.book(snapshot)
        payload = dict(day=day.stem, broker=broker, previous=previous, source=study.digest(day),
                       equity_usd=result["equity_usd"], halt=result["halt"],
                       decisions=[t for t in result["ledger"] if t["day"] == day.stem])
        if not target.exists():
            with publication_lock(folder):
                if (folder / "STOP.json").exists():
                    break
                if not target.exists():
                    study.publish(target, payload)
        require(target.read_bytes() == canonical(payload).encode(), "Paper ledger drift")
        previous = sha256(canonical(payload).encode()).hexdigest()
        last = day.stem
    booked = {k: dict(v, ledger=[t for t in v["ledger"] if last and t["day"] <= last])
              for k, v in reports.items()}
    result = midnight_portfolio.book(booked)
    result.update(last=last, pending=last != reports["GBPUSD"]["last"])
    if (folder / "STOP.json").exists():
        result["halt"] = "Emergency stop"
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["register", "sync", "stop"])
    cli.add_argument("--root", type=Path, default=study.study_root())
    args = cli.parse_args()
    if args.action == "stop":
        stop(args.root)
    else:
        if args.action == "register":
            register(args.root, study.inputs())
        for b in FEEDS:
            for sample in ("historical", "prospective"):
                result = portfolio(args.root, study.inputs(), b, sample, publish=True)
                print(b, sample, {k: v for k, v in result.items() if k != "ledger"})
