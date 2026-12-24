"""Build strictly dated research examples. Never import a candidate into a paper book."""
import argparse
from collections import Counter
from datetime import date
import hashlib
from pathlib import Path

import numpy as np

from research_backend.app import agent_charges
from scripts import india_indices as indices, india_upstox as source
from scripts.india_context import CONTEXT, context_features
from scripts.india_features import FEATURES, examples
from scripts.india_train import regular_sessions


def prepare(raw, out, venue, start, end):
    if venue not in ("NSE", "BSE"):
        raise ValueError("Expected a cash venue")
    index, receipts = indices.read_indices(raw, start, end)
    counts, schedules, parts = Counter(), {}, []
    missing = np.full(360, np.nan)
    quarantine = []
    for path, asset, a, b in source.pages(raw, venue, start, end):
        packet = source.read_page(path, asset, a, b)
        receipts[path.name] = packet["digest"]
        for day, bars in regular_sessions(packet, venue, counts, schedules, quarantine=quarantine):
            x, net, minute = examples(bars)
            sector = index.get((indices.MAPPING[asset.symbol], day), missing)
            broad = index.get((indices.BROAD, day), missing)
            extra = context_features(bars, minute, sector, broad)
            valid = np.isfinite(extra).all(axis=1)
            counts["missing_context"] += int((~valid).sum())
            if not valid.any():
                continue
            design = np.column_stack([x, extra])[valid]
            net, minute = net[valid], minute[valid]
            for j in np.flatnonzero(np.isfinite(net)):
                i = minute[j]
                buy, sell = int(bars[i+1, 1]), int(bars[i+15, 4])
                net[j] -= 10000 * sum(agent_charges.india(venue, buy, sell).values()) / buy
            parts.append((design, net, np.full(len(net), day.isoformat()), np.full(len(net), asset.symbol), minute))
    if not parts:
        raise ValueError("No aligned data")
    x, net, days, symbols, minute = (np.concatenate(col) for col in zip(*parts))
    if not np.isfinite(x).all() or set(symbols) != set(source.LISTINGS):
        raise ValueError("Incomplete features or listings")
    counts.update(samples=len(net), unpriced=int(np.isnan(net).sum()), days=len(np.unique(days)))
    out.mkdir(parents=True, exist_ok=True)
    path = out/f"{venue}-{start.year}.npz"
    with path.open("xb") as f:
        np.savez_compressed(f, x=x, net=net, days=days, symbols=symbols, minute=minute)
    info = dict(venue=venue, start=str(start), end=str(end), counts=dict(counts), receipts=receipts, quarantine=quarantine,
                features=FEATURES + CONTEXT, sector=indices.MAPPING, broad=indices.BROAD,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    path.with_suffix(".json").write_bytes(source.encode(info))
    print(path.name, counts, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("venue", choices=("NSE", "BSE"))
    parser.add_argument("year", type=int, choices=range(2022, 2027))
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    a = date(args.year, 1, 1)
    b = min(date(args.year, 12, 31), date(2026, 12, 23))
    if args.fetch:
        import asyncio
        asyncio.run(source.collect(args.root, a, b))
        asyncio.run(indices.collect(args.root, a, b))
    prepare(args.root, args.destination, args.venue, a, b)


if __name__ == "__main__":
    main()
