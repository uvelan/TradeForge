"""Read the fixed Upstox walk-forward archive offline. No outcome labels used for scores or decisions."""

import json
from collections import Counter
from datetime import date

import numpy as np

from scripts import boosting, india_indices, india_upstox, india_walk
from scripts.india_context import context_features
from scripts.india_features import examples
from scripts.india_train import regular_sessions
from scripts.india_validation import folds, select_config


def forecast(folder, venue, data, manifests):
    """Recreate scores and cutoffs before any historical simulator sees a price path."""
    x, _, days, symbols, minutes = data
    report = json.loads((folder / "report.json").read_bytes())
    if (venue not in ("NSE", "BSE") or report["venue"] != venue or report["provider"] != "UPSTOX"
            or report["diagnostic_only"] is not True or report["order_authority"] is not False
            or report["promoted"] is not False or report["features"] != list(india_walk.ALL)
            or report["source_sha256"] != [m["sha256"] for m in manifests]):
        raise ValueError("Incompatible offline archive")
    output = {}
    saved = [*report["folds"], report["final_audit"]]
    with np.load(folder / "predictions.npz", allow_pickle=False) as archive:
        columns = {key: archive[key] for key in ("day", "minute", "symbol", "candidate_score")}
    available = []
    grid = {f"{m[0]}-{q}" for m in india_walk.MODELS[1:] for q in india_walk.QUANTILES}
    if {t["fold"] for t in report["trials"]} != {r["fold"] for r in saved}:
        raise ValueError("Unexpected validation journal")
    offset = 0
    for (first, fit, valid, test), meta in zip(folds(days), saved, strict=True):
        expected = dict(fold=first, train_end=max(days[fit]), valid_start=min(days[valid]),
                        valid_end=max(days[valid]), test_start=min(days[test]), test_end=max(days[test]),
                        samples=int(test.sum()))
        if any(meta[k] != v for k, v in expected.items()):
            raise ValueError("Unexpected train, validation or test dates")
        available.append(first)
        current = [t for t in report["trials"] if t["fold"] == first]
        journal = [t for t in report["trials"] if t["fold"] in available]
        if ({t["config_id"] for t in current} != grid or len(current) != len(grid)
                or select_config(journal, available) != meta["config_id"]):
            raise ValueError("Validation winner mismatch")
        winner = next(t for t in current if t["config_id"] == meta["config_id"])
        model = boosting.load(folder / f"{first}.ubj", meta["model_sha256"], scope=venue)
        family, _, quantile = meta["config_id"].rpartition("-")
        if (family not in {m[0] for m in india_walk.MODELS[1:]} or float(quantile) not in india_walk.QUANTILES
                or model.feature_name() != list(india_walk.ALL)):
            raise ValueError("Unexpected model or threshold family")
        threshold = float(np.quantile(model.predict(x[valid], num_threads=1), float(quantile)))
        if (not np.isfinite(threshold) or threshold != meta["candidate"]["threshold"]
                or threshold != winner["threshold"] or model.current_iteration() != winner["rounds"]
                or model.current_iteration() != meta["candidate"]["rounds"]):
            raise ValueError("Validation threshold mismatch")
        scores = model.predict(x[test], num_threads=1)
        if not np.isfinite(scores).all():
            raise ValueError("Missing historical prediction")
        end = offset + len(scores)
        for key, values in zip(columns, (days[test], minutes[test], symbols[test], scores), strict=True):
            if not np.array_equal(columns[key][offset:end], values):
                raise ValueError(f"Historical prediction mismatch in {key}")
        offset = end
        for row, score in zip(np.flatnonzero(test), scores, strict=True):
            key = str(days[row]), str(symbols[row])
            minute = int(minutes[row])
            signals = output.setdefault(key, {})
            if minute != minutes[row] or minute not in range(30, 345, 5) or minute in signals:
                raise ValueError("Invalid or duplicate prediction")
            signals[minute] = (row, bool(score >= threshold))
    if any(len(col) != offset for col in columns.values()):
        raise ValueError("Unmatched predictions")
    return output


def verified_design(bars, sector, broad, rows, design):
    """Match the complete feature population, including observations without a priced future."""
    values, _, minutes = examples(bars)
    context = context_features(bars, minutes, sector, broad)
    valid = np.isfinite(context).all(axis=1)
    expected = minutes[valid]
    if sorted(rows) != list(expected):
        raise ValueError("Candle and forecast coverage disagree")
    if rows:
        actual = design[[rows[m][0] for m in expected]]
        if not np.allclose(actual, np.column_stack([values, context])[valid], rtol=1e-12, atol=1e-12):
            raise ValueError("Archived features disagree with candles")
    return {int(i): take for i, (_, take) in rows.items()}


def history(raw, dataset, models, venue):
    """Yield each dated test session once. Eligibility dates come from the frozen dataset."""
    data, manifests = india_walk.load_data(dataset, venue)
    rows = forecast(models / venue, venue, data, manifests)
    dates = {date.fromisoformat(day) for day, _ in rows}
    missing = np.full(360, np.nan)
    for meta in manifests[1:]:
        start, end = map(date.fromisoformat, (meta["start"], meta["end"]))
        schedules = {date.fromordinal(i): date.fromordinal(i) in dates
                     for i in range(start.toordinal(), end.toordinal() + 1)}
        indices, receipts = india_indices.read_indices(raw, start, end)
        sessions = {day: {} for day in sorted(dates) if start <= day <= end}
        quarantine = []
        counts = Counter()
        for path, asset, a, b in india_upstox.pages(raw, venue, start, end):
            packet = india_upstox.read_page(path, asset, a, b)
            receipts[path.name] = packet["digest"]
            for day, bars in regular_sessions(packet, venue, counts, schedules, quarantine=quarantine):
                symbol = asset.symbol
                if symbol in sessions[day]:
                    raise ValueError("Duplicate listing session")
                signals = verified_design(
                    bars, indices.get((india_indices.MAPPING[symbol], day), missing),
                    indices.get((india_indices.BROAD, day), missing),
                    rows.pop((str(day), symbol), {}), data[0],
                )
                sessions[day][symbol] = (bars, signals)
        if receipts != meta["receipts"] or quarantine != meta.get("quarantine", []):
            raise ValueError("Unverified candle archive or quarantine")
        if any(start.isoformat() <= day <= end.isoformat() for day, _ in rows):
            raise ValueError("Unmatched listing predictions")
        yield from sessions.items()
    if rows:
        raise ValueError("Unmatched dates")
