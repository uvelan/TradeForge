"""Fit independent NSE and BSE Upstox candidates, without changing any running policy."""
import argparse
import asyncio
import csv
from collections import Counter, defaultdict
from datetime import date, datetime, time
import hashlib
import json
from pathlib import Path

import numpy as np
from fastapi import HTTPException

from research_backend.app import agent_charges
from research_backend.app.markets import calendar
from research_backend.app.markets.contracts import IST, units
from scripts import india_upstox as source
from scripts.india_features import FEATURES, examples, selections, split_days


def regular_sessions(packet, venue, counts, schedules, *, quarantine=None):
    disputed = set()
    data = packet["data"]
    by_day = defaultdict(dict)
    for row in data["candles"]:
        counts["raw"] += 1
        if not isinstance(row, list) or len(row) < 6:
            raise ValueError("Invalid candle")
        ts = datetime.fromisoformat(row[0])
        if ts.tzinfo is None or ts.second or ts.microsecond:
            raise ValueError("Expected a zoned minute")
        ts = ts.astimezone(IST)
        day = ts.date()
        if not data["start"] <= str(day) <= data["end"]:
            raise ValueError("Date outside source page")
        minute = ts.hour*60 + ts.minute - 555
        # Use the same continuous window in every month. Exclude the close auction.
        if not 0 <= minute < 360:
            counts["outside_window"] += 1
            continue
        bars = by_day[day]
        if minute in bars:
            raise ValueError("Duplicate exchange minute")
        o, h, low, c = (units(v, 100) for v in row[1:5])
        if not low <= min(o, c) <= max(o, c) <= h:
            if quarantine is None or minute != 0:
                raise ValueError("Inconsistent OHLC")
            # A contradictory first print invalidates cumulative VWAP for that listing-day.
            quarantine.append(dict(symbol=data["symbol"], at=row[0], reason="INVALID_OPEN_OHLC"))
            disputed.add(day)
        if quarantine is not None and minute == 0 and isinstance(row[5], (float, int)) and row[5] < 0:
            quarantine.append(dict(symbol=data["symbol"], at=row[0], reason="NEGATIVE_OPEN_VOLUME"))
            disputed.add(day)
            bars[minute] = None
            continue
        bars[minute] = [minute, o, h, low, c, units(row[5], 1, zero=True)]
    for day, bars in sorted(by_day.items()):
        if day in disputed:
            counts["quarantined_bars"] += len(bars)
            continue
        if day not in schedules:
            start = int(datetime.combine(day, time(9, 15), IST).timestamp()) * 1000
            try:
                segments = calendar.segments(venue, day)
            except HTTPException as exc:
                if exc.detail not in ("Weekend without a special session", "Exchange closure recorded for this date"):
                    raise
                segments = []
            schedules[day] = any(a <= start and b >= start + 360*60000 for a,b in segments)
        if not schedules[day]:
            counts["calendar_excluded"] += len(bars)
            continue
        # Missing minutes have zero volume and cannot generate features or executable labels.
        block = np.zeros((360, 6), dtype=np.int64)
        block[:, 0] = np.arange(360)
        for m, row in bars.items():
            block[m] = row
        counts["observed"] += len(bars)
        counts["missing_minutes"] += 360 - len(bars)
        counts["zero_volume"] += sum(row[5] == 0 for row in bars.values())
        yield day, block


def dataset(root, venue, start, end):
    parts, hashes, schedules = [], {}, {}
    counts = Counter()
    for path, asset, a, b in source.pages(root, venue, start, end):
        packet = source.read_page(path, asset, a, b)
        hashes[path.name] = packet["digest"]
        for day, bars in regular_sessions(packet, venue, counts, schedules):
            x, gross, idx = examples(bars)
            net = gross.copy()
            for j in np.flatnonzero(np.isfinite(gross)):
                i = idx[j]
                buy, sell = int(bars[i+1, 1]), int(bars[i+15, 4])
                cost = sum(agent_charges.india(venue, buy, sell).values())
                net[j] -= cost * 10000 / buy
            if len(idx):
                parts.append((x, net, np.full(len(idx), day.isoformat()), np.full(len(idx), asset.symbol), idx))
    if not parts:
        raise ValueError("No eligible examples")
    x, net, days, symbols, minute = (np.concatenate(items) for items in zip(*parts))
    if set(symbols) != set(source.LISTINGS) or not np.isfinite(x).all():
        raise ValueError("Missing symbol or invalid features")
    counts["unpriced_labels"] = int(np.isnan(net).sum())
    return x, net, days, symbols, minute, dict(counts), hashes


def fit(root, venue, start, end, out):
    import lightgbm as lgb
    x, net, day, symbol, minute, counts, hashes = dataset(root, venue, start, end)
    train, validation, test = split_days(day)
    priced = np.isfinite(net)
    train_rows, val_rows = train & priced, validation & priced
    for mask in (train_rows, val_rows, test & priced):
        if set(symbol[mask]) != set(source.LISTINGS) or len(np.unique(net[mask] > 0)) < 2:
            raise ValueError("Insufficient coverage")
    def inputs(mask):
        return lgb.Dataset(x[mask], label=(net[mask] > 0).astype(int), feature_name=list(FEATURES))

    params = dict(objective="binary", metric="binary_logloss", learning_rate=.05, num_leaves=15,
                  min_data_in_leaf=200, num_threads=3, seed=42, deterministic=True, force_col_wise=True,
                  verbosity=-1)
    model = lgb.train(params, inputs(train_rows), num_boost_round=200, valid_sets=[inputs(val_rows)],
                      callbacks=[lgb.early_stopping(20, verbose=False)])
    out.mkdir(parents=True, exist_ok=False)
    path = out/"model.txt"
    model.save_model(str(path))
    prob = model.predict(x, num_threads=3)
    restored = lgb.Booster(model_file=str(path))
    if not np.allclose(prob, restored.predict(x, num_threads=3), atol=1e-12, rtol=0):
        raise ValueError("Model did not round trip")
    threshold = float(np.quantile(prob[validation], .90))
    selected = selections(prob, day, symbol, minute, threshold)
    baseline = selections(prob, day, symbol, minute, 0.)
    def metrics(mask):
        def summary(active):
            values = net[mask & active & priced]
            return dict(priced=int(len(values)), unpriced=int((mask & active & ~priced).sum()),
                        win_rate=float(np.mean(values > 0)) if len(values) else None,
                        mean_net_bps=float(values.mean()) if len(values) else None)
        return dict(start=min(day[mask].tolist()),
                    end=max(day[mask].tolist()), days=len(np.unique(day[mask])), samples=int(mask.sum()),
                    scored=summary(selected), unfiltered=summary(baseline))
    report = dict(venue=venue, provider="UPSTOX", diagnostic_only=True, order_authority=False,
                  promoted=False, symbols=source.LISTINGS, features=FEATURES, counts=counts,
                  quantity_shares=1, horizon_minutes=15, costs="TradeForge agent_charges.india; no spread or slippage",
                  threshold=threshold, rounds=model.current_iteration(), model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  training=metrics(train), validation=metrics(validation), holdout=metrics(test))
    np.savez_compressed(out/"holdout.npz", day=day[test], symbol=symbol[test], minute=minute[test],
                        probability=prob[test], selected=selected[test], net_bps=net[test], features=x[test])
    (out/"pages.json").write_bytes(source.encode(hashes))
    (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(venue, counts, report["holdout"], flush=True)


def write_summary(run):
    """Reload both candidates and export a verified per-listing holdout breakdown."""
    rows = []
    import lightgbm as lgb
    for venue in ("NSE", "BSE"):
        directory = run / venue
        report = json.loads((directory/"report.json").read_bytes())
        model_file = directory/"model.txt"
        if (report["venue"] != venue or report["order_authority"] is not False
                or hashlib.sha256(model_file.read_bytes()).hexdigest() != report["model_sha256"]):
            raise ValueError("Unexpected candidate")
        model = lgb.Booster(model_file=str(model_file))
        with np.load(directory/"holdout.npz", allow_pickle=False) as data:
            net, symbol, day = data["net_bps"], data["symbol"], data["day"]
            probability = model.predict(data["features"], num_threads=3)
            selected = selections(probability, day, symbol, data["minute"], report["threshold"])
            if (not np.allclose(probability, data["probability"], rtol=0, atol=1e-12)
                    or not np.array_equal(selected, data["selected"])):
                raise ValueError("Holdout did not reproduce")
            for name in sorted(set(symbol)):
                group = symbol == name
                chosen = group & selected
                outcomes = net[chosen & np.isfinite(net)]
                rows.append(dict(venue=venue, symbol=name, first_day=min(day[group]), last_day=max(day[group]),
                                 priced=len(outcomes), unpriced=int(chosen.sum())-len(outcomes),
                                 wins=int((outcomes > 0).sum()),
                                 win_pct=round(100*float((outcomes > 0).mean()), 3) if len(outcomes) else None,
                                 mean_net_bps=round(float(outcomes.mean()), 4) if len(outcomes) else None))
    with (run/"symbol-holdout.csv").open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    raw = args.root/"raw"
    if not args.offline:
        asyncio.run(source.collect(raw, args.start, args.end))
    run = args.root/"runs"/datetime.now(IST).strftime("%Y%m%d-%H%M%S-%f")
    print(run, flush=True)
    for venue in ("NSE", "BSE"):
        fit(raw, venue, args.start, args.end, run/venue)
    write_summary(run)


if __name__ == "__main__":
    main()
