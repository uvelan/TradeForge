"""Train or evaluate a private, offline execution experiment from pinned session files."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np

from scripts import execution_learning as ml
from scripts import fx_retest_learning as fx
from scripts import india_signal_quality as india
from scripts.execution_validation import compare


def sessions(index, venue, *, first=None, end=None, delay=250):
    """A hash-pinned NPZ per dated instrument. Never concatenate market data across symbols."""
    if any(bound is not None and date.fromisoformat(bound).isoformat() != bound for bound in (first, end)):
        raise ValueError("Expected canonical YYYY-MM-DD boundaries")
    spec = json.loads(index.read_bytes())
    if end is not None and spec.get("training_allowed") is not True:
        raise ValueError("Research inputs must be cleared for training")
    if spec["venue"] != venue or spec["unit"] != ("utc-ms-points" if venue == "FX" else "ist-minute-paise"):
        raise ValueError("Unexpected units or venue")
    rows = []
    seen = set()
    tape = {}
    for entry in spec["sessions"]:
        day, symbol = entry["day"], entry["symbol"]
        key = day, symbol
        if (
            not symbol
            or key in seen
            or date.fromisoformat(day).isoformat() != day
            or (first is not None and day < first)
            or (end is not None and day >= end)
        ):
            raise ValueError("Duplicate session or invalid period")
        seen.add(key)
        path = index.parent / entry["file"]
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                raise ValueError("Changed session")
            stream.seek(0)
            with np.load(stream, allow_pickle=False) as data:
                if venue == "FX":
                    rows.extend(fx.events(symbol, day, data["ms"], data["bid"], data["ask"], delay))
                else:
                    bars = data["bars"]
                    rows.extend(india.events(venue, day, symbol, bars))
                    if first is not None:
                        tape[key] = bars
    return rows, tape


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fit", "test"])
    parser.add_argument("venue", choices=["NSE", "BSE", "FX"])
    parser.add_argument("index", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--validation")
    parser.add_argument("--test")
    parser.add_argument("--stress", action="store_true")
    args = parser.parse_args()
    names = fx.FEATURES if args.venue == "FX" else india.FEATURES
    if args.action == "fit":
        if not args.validation or not args.test or args.stress:
            parser.error("Fit requires --validation and --test without stress")
        if any(date.fromisoformat(d).isoformat() != d for d in (args.validation, args.test)):
            raise ValueError("Expected canonical YYYY-MM-DD boundaries")
        rows, _ = sessions(args.index, args.venue, end=args.test)
        report = ml.fit(args.folder, args.venue, rows, names, args.validation, args.test)
    else:
        if args.validation or args.test:
            parser.error("Test uses the model's frozen date")
        meta = json.loads((args.folder / "manifest.json").read_bytes())
        rows, tape = sessions(args.index, args.venue, first=meta["test"], delay=1000 if args.stress else 250)
        report, _ = compare(args.folder, args.venue, rows, names, tape, slip=5 if args.stress else 2)
        report["stress"] = args.stress
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
