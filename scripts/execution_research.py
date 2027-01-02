"""Train or evaluate a private, offline execution experiment from pinned session files."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from scripts import execution_learning as ml
from scripts import fx_retest_learning as fx
from scripts import india_signal_quality as india
from scripts.execution_validation import compare


def sessions(index, venue, *, first=None, end=None, delay=250):
    """Read one verified session per dated instrument."""
    rows, tape, _ = _read_sessions(index, venue, first=first, end=end, delay=delay)
    return rows, tape


def _identity(*arrays):
    # ZIP metadata, compression and array storage order are not session identity.
    h = hashlib.sha256()
    for a in arrays:
        if a.dtype != np.int64:
            raise ValueError("Expected int64 session")
        h.update(str(a.shape).encode("ascii"))
        h.update(a.tobytes(order="C"))
    return h.hexdigest()


def _read_sessions(index, venue, *, first=None, end=None, delay=250, forbidden=()):
    if type(delay) is not int or delay not in (250, 500, 1000):
        raise ValueError("Unsupported execution delay")
    if any(bound is not None and not ml.canonical(bound) for bound in (first, end)):
        raise ValueError("Expected canonical YYYY-MM-DD boundaries")
    spec = json.loads(index.read_bytes())
    if not isinstance(spec, dict):
        raise ValueError("Invalid session index")
    if end is not None and spec.get("training_allowed") is not True:
        raise ValueError("Research inputs must be cleared for training")
    if (
        venue not in ("NSE", "BSE", "FX")
        or spec.get("venue") != venue
        or spec.get("unit") != ("utc-ms-points" if venue == "FX" else "ist-minute-paise")
    ):
        raise ValueError("Unexpected units or venue")
    if not isinstance(spec.get("sessions"), list) or not spec["sessions"]:
        raise ValueError("Empty or invalid session index")
    rows = []
    seen = set()
    paths = set()
    identities = set()
    tape = {}
    for entry in spec["sessions"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str) or not entry["file"].strip():
            raise ValueError("Invalid session file")
        day, symbol = entry.get("day"), entry.get("symbol")
        key = day, symbol
        if (
            type(symbol) is not str
            or not symbol.strip()
            or symbol != symbol.strip()
            or not ml.canonical(day)
            or key in seen
            or (first is not None and day < first)
            or (end is not None and day >= end)
        ):
            raise ValueError("Duplicate session or invalid period")
        seen.add(key)
        path = (index.parent / entry["file"]).resolve(strict=True)
        if path in paths:
            raise ValueError("Reused session path")
        paths.add(path)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != entry.get("sha256"):
                raise ValueError("Changed session")
            stream.seek(0)
            data = np.load(stream, allow_pickle=False)
            if not isinstance(data, np.lib.npyio.NpzFile):
                raise ValueError("Expected an NPZ session")
            with data:
                fields = ("ms", "bid", "ask") if venue == "FX" else ("bars",)
                if sorted(data.files) != sorted(fields):
                    raise ValueError("Unexpected session arrays")
                arrays = tuple(data[k] for k in fields)
                if venue == "FX" and any(a.ndim != 1 for a in arrays):
                    raise ValueError("Expected FX vectors")
        source = _identity(*arrays)
        if source in identities or source in forbidden:
            raise ValueError("Reused session data")
        identities.add(source)
        if venue == "FX":
            rows.extend(fx.events(symbol, day, *arrays, delay, strict_cost=False))
        else:
            (bars,) = arrays
            rows.extend(india.events(venue, day, symbol, bars))
            if first is not None:
                tape[key] = bars
    return rows, tape, identities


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
        ml.boundaries(args.validation, args.test)
        rows, _, identities = _read_sessions(args.index, args.venue, end=args.test)
        report = ml.fit(args.folder, args.venue, rows, names, args.validation, args.test, training_sessions=identities)
    else:
        if args.validation or args.test:
            parser.error("Test uses the model's frozen date")
        meta = json.loads((args.folder / "manifest.json").read_bytes())
        ml.boundaries(meta.get("validation"), meta.get("test"))
        if meta.get("quote_policy") != (ml.FX_LEGACY if args.venue == "FX" else ml.CASH):
            raise ValueError("Unrecognized NPZ execution policy. Refit required.")
        ml.validate_sources(meta.get("training_sessions"))
        if not meta["training_sessions"]:
            raise ValueError("NPZ evaluation requires a session-bound fit")
        rows, tape, _ = _read_sessions(
            args.index,
            args.venue,
            first=meta["test"],
            delay=1000 if args.stress else 250,
            forbidden=set(meta["training_sessions"]),
        )
        report, _ = compare(args.folder, args.venue, rows, names, tape, slip=5 if args.stress else 2)
        report["stress"] = args.stress
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
