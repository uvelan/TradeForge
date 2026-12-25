"""Expand by whole trading days and rank only validation history available at the split."""
import numpy as np


def folds(days):
    # October and later dates cannot enter selection for earlier forecasts.
    unique, inverse = np.unique(days, return_inverse=True)
    dates = unique.astype("datetime64[D]")
    if not np.array_equal(dates.astype(str), unique) or dates[0] < np.datetime64("2022-01-01"):
        raise ValueError("Invalid date range")
    bounds = ("2023-01-01", "2024-01-01", "2025-01-01", "2026-01-01", "2026-10-01", "2026-12-24")
    if dates[-1] >= np.datetime64(bounds[-1]):
        raise ValueError("Unexpected future records")
    for first, last in zip(bounds, bounds[1:]):
        start, stop = np.datetime64(first), np.datetime64(last)
        valid_start = start - np.timedelta64(90, "D")
        fit = dates < valid_start
        valid = (dates >= valid_start) & (dates < start)
        test = (dates >= start) & (dates < stop)
        audit = first == "2026-10-01"
        if fit.sum() < 150 or valid.sum() < 40 or test.sum() < (40 if audit else 120):
            raise ValueError(f"Insufficient trading days at {first}")
        yield first, fit[inverse], valid[inverse], test[inverse]


def select_config(records, available):
    """Use earlier and current validation blocks only. Break ties by configuration ID."""
    groups = {}
    for r in records:
        if r["split"] != "validation" or r["fold"] not in available:
            raise ValueError("Future or test results cannot enter selection")
        blocks = groups.setdefault(r["config_id"], {})
        if r["fold"] in blocks:
            raise ValueError("Duplicate validation block")
        blocks[r["fold"]] = r
    ranked = []
    for name, blocks in groups.items():
        if set(blocks) != set(available):
            continue
        values = []
        for r in blocks.values():
            total = r["priced"] + r["unpriced"]
            if r["priced"] < 100 or r["unpriced"] * 100 >= total * 3:
                break
            values.append(r["mean_net_bps"])
        if len(values) == len(available) and np.all(np.isfinite(values)):
            # Favor positive blocks, then penalize dispersion in mean return.
            ranked.append((-sum(v > 0 for v in values), np.std(values)-np.mean(values), -min(values), name))
    if not ranked:
        raise ValueError("No configuration passed validation coverage")
    return min(ranked)[-1]
