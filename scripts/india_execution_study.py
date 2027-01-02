"""Separate offline India labels and validation for the one-share timer.

Never mix these labels with frozen next-open models. Features and selection
must be computed before reading the outcome. Missing outcomes remain NaN.
"""

import numpy as np

from scripts.india_cost_study import SLIPPAGE, SLOTS, cost, exit_price, friction
from scripts.india_protection import CAP_PAISE


def timer_label(venue, bars, minute, slip=2):
    """Net basis points from the same entry, exit and costs as Book.session."""
    if (
        venue not in ("NSE", "BSE")
        or type(minute) is not int
        or minute not in SLOTS
        or type(slip) is not int
        or slip not in SLIPPAGE
        or bars.shape != (360, 6)
        or bars.dtype != np.int64
    ):
        raise ValueError("Invalid timer inputs")
    if bars[minute + 1, 5] <= 0:
        return np.nan
    price = int(bars[minute + 1, 4])
    buy = price + friction(price, slip)
    # A new book could never fill this entry. Accumulated losses remain book-specific.
    if buy + cost(venue, buy, buy) > CAP_PAISE:
        return np.nan
    result = exit_price(bars, minute, buy, False)
    if result is None:
        return np.nan
    _, raw, _ = result
    sell = raw - friction(raw, slip)
    return 10000 * (sell - buy - cost(venue, buy, sell)) / buy


def positive(scores, threshold):
    """A top percentile alone can still select negative expected returns."""
    if not np.isfinite(threshold) or not np.isfinite(scores).all():
        raise ValueError("Invalid return estimates")
    return (scores > 0) & (scores >= threshold)


def qualified(validation):
    """Independent prior validation book, using the existing 100 outcome floor."""
    return validation["unresolved"] is None and validation["closed"] >= 100 and validation["net"] > 0


def replay(venue, bars, day_indices, symbol_indices, minutes, active, slip=2):
    """One independent, non-resetting book. Array order follows the archived listings."""
    from itertools import groupby

    from scripts.india_cost_study import LISTINGS, Book

    names = tuple(LISTINGS)
    if (
        venue not in ("NSE", "BSE")
        or type(slip) is not int
        or slip not in SLIPPAGE
        or bars.shape[1:] != (len(names), 360, 6)
        or bars.dtype != np.int64
        or active.ndim != 1
        or active.dtype != np.bool_
        or any(a.shape != active.shape or a.dtype.kind not in "iu" for a in (day_indices, symbol_indices, minutes))
    ):
        raise ValueError("Invalid replay inputs")
    selected = np.flatnonzero(active)
    order = np.lexsort((symbol_indices[selected], minutes[selected], day_indices[selected]))
    book = Book(venue, "timer", slip)
    for day, rows in groupby(selected[order], key=day_indices.__getitem__):
        opportunities = []
        seen = set()
        for row in rows:
            minute, symbol = int(minutes[row]), int(symbol_indices[row])
            if (
                not 0 <= day < len(bars)
                or not 0 <= symbol < len(names)
                or minute not in SLOTS
                or (symbol, minute) in seen
            ):
                raise ValueError("Bad or duplicate timer key")
            seen.add((symbol, minute))
            block = bars[day, symbol]
            if not (block[minute - 20 : minute + 1, 5] > 0).all():
                raise ValueError("Unverified trigger history")
            opportunities.append((minute, names[symbol], block, True))
        book.session(int(day), opportunities)
    return book.report(len(selected))


def walk_forward(venue, data, bars, dates):
    """Train only on prior days, then freeze the cutoff and validation veto for each fold.

    Input must be the verified ten-name training archive with matching session bars.
    The ungated arm is retained to distinguish prediction quality from abstention.
    """
    from scripts import india_walk
    from scripts.india_cost_study import LISTINGS
    from scripts.india_validation import folds

    x, _, days, symbols, minutes = data
    unique, di = np.unique(days, return_inverse=True)
    if not np.array_equal(unique, dates) or len(bars) != len(unique):
        raise ValueError("Mismatched calendar")
    names = tuple(LISTINGS)
    si = np.array([names.index(s) for s in symbols])
    labels = np.array([timer_label(venue, bars[d, s], int(m)) for d, s, m in zip(di, si, minutes, strict=True)])
    (config,) = (item for item in india_walk.MODELS if item[0] == "stable_returns")
    research = np.zeros(len(days), dtype=bool)
    guarded = np.zeros_like(research)
    journal = []
    for first, fit, valid, test in folds(days):
        model = india_walk.train(x, labels, fit, valid, config)
        predictions = model.predict(x[valid], num_threads=3)
        cutoff = float(np.quantile(predictions, 0.99))
        validation = replay(venue, bars, di[valid], si[valid], minutes[valid], positive(predictions, cutoff))
        accepted = qualified(validation)
        research[test] = positive(model.predict(x[test], num_threads=3), cutoff)
        guarded[test] = research[test] & accepted
        journal.append(
            dict(
                first=first,
                train_end=str(max(days[fit])),
                valid_end=str(max(days[valid])),
                threshold=cutoff,
                signals=int(research[test].sum()),
                qualified=accepted,
                validation={k: validation[k] for k in ("closed", "net", "unresolved")},
            )
        )
    return journal, research, guarded


def load_verified(raw, dataset, venue):
    """Rebuild the ordered training inputs from the original ten-name archive."""
    from collections import Counter
    from datetime import date

    from scripts import india_indices, india_upstox, india_walk
    from scripts.india_cost_history import verified_design
    from scripts.india_train import regular_sessions

    data, manifests = india_walk.load_data(dataset, venue)
    x, _, days, symbols, minutes = data
    names = list(india_upstox.LISTINGS)
    dates = np.unique(days)
    positions = {date.fromisoformat(day): i for i, day in enumerate(dates)}
    bars = np.zeros((len(dates), len(names), 360, 6), dtype=np.int64)
    missing = np.full(360, np.nan)
    # Each input key must map to exactly one bar. Check the full features too.
    pending = {}
    for i, (d, s, m) in enumerate(zip(days, symbols, minutes, strict=True)):
        group = pending.setdefault((d, s), {})
        if m in group:
            raise ValueError("Duplicate training observation")
        group[m] = (i, False)
    for meta in manifests:
        first, last = map(date.fromisoformat, (meta["start"], meta["end"]))
        schedule = {
            date.fromordinal(i): date.fromordinal(i) in positions
            for i in range(first.toordinal(), last.toordinal() + 1)
        }
        context, receipts = india_indices.read_indices(raw, first, last)
        quarantine = []
        stats = Counter()
        for path, asset, a, b in india_upstox.pages(raw, venue, first, last):
            packet = india_upstox.read_page(path, asset, a, b)
            receipts[path.name] = packet["digest"]
            for day, block in regular_sessions(packet, venue, stats, schedule, quarantine=quarantine):
                row = bars[positions[day], names.index(asset.symbol)]
                if row.any():
                    raise ValueError("Duplicate session")
                verified_design(
                    block,
                    context.get((india_indices.MAPPING[asset.symbol], day), missing),
                    context.get((india_indices.BROAD, day), missing),
                    pending.pop((str(day), asset.symbol), {}),
                    x,
                )
                row[:] = block
        if receipts != meta["receipts"] or quarantine != meta.get("quarantine", []):
            raise ValueError("Archive or quarantine changed")
    if pending:
        raise ValueError("Missing training observations")
    return data, bars, dates


def study(venue, data, bars, dates):
    from scripts.india_cost_study import LISTINGS

    journal, research, guarded = walk_forward(venue, data, bars, dates)
    _, _, days, symbols, minutes = data
    di = np.searchsorted(dates, days)
    si = np.array([tuple(LISTINGS).index(s) for s in symbols])
    summary = {}
    for name, mask in (("positive", research), ("validated", guarded)):
        report = replay(venue, bars, di, si, minutes, mask)
        summary[name] = {k: v for k, v in report.items() if k != "trades"}
        summary[name]["signals"] = int(mask.sum())
    return dict(
        venue=venue,
        diagnostic_only=True,
        order_authority=False,
        promoted=False,
        label="timer-close-open-2bp-capped-v2",
        folds=journal,
        books=summary,
    )


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("venue", choices=("NSE", "BSE"))
    args = parser.parse_args()
    report = study(args.venue, *load_verified(args.raw, args.dataset, args.venue))
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
