"""Offline walk-forward optimization of NSE and BSE models on fixed Upstox pages."""
import argparse
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from scripts.india_context import CONTEXT
from scripts.india_features import FEATURES, selections
from scripts.india_indices import BROAD, MAPPING, NAMES
from scripts.india_upstox import LISTINGS
from scripts.india_validation import folds, select_config

ALL = FEATURES + CONTEXT
# Model name, optimization target, leaves, minimum samples per leaf, L2 penalty.
MODELS = (("reference", "binary", 15, 200, 0.),
          ("classifier", "binary", 15, 200, 0.),
          ("smooth", "binary", 7, 600, 5.),
          ("returns", "regression", 15, 500, 10.),
          ("stable_returns", "regression", 7, 1200, 30.))
QUANTILES = (.90, .965, .99)


def load_data(folder, venue):
    parts, manifests = [], []
    for year in range(2022, 2027):
        path = folder/f"{venue}-{year}.npz"
        info = json.loads(path.with_suffix(".json").read_bytes())
        if (info["venue"] != venue or info["start"] != f"{year}-01-01"
                or info["end"] != min(f"{year}-12-31", "2026-12-23")
                or tuple(info["features"]) != ALL or info["sector"] != MAPPING or info["broad"] != BROAD
                or len(info["receipts"]) != (len(LISTINGS) + len(NAMES))*12
                or hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"]):
            raise ValueError(f"Unverified dataset {path.name}")
        with np.load(path, allow_pickle=False) as d:
            part = tuple(d[k] for k in ("x", "net", "days", "symbols", "minute"))
        x, net, day, sym, minute = part
        if (x.shape != (len(net), len(ALL)) or not np.isfinite(x).all() or np.isinf(net).any()
                or set(sym) != set(LISTINGS) or np.any(day < info["start"]) or np.any(day > info["end"])):
            raise ValueError(f"Unexpected inputs for {year}")
        parts.append(part)
        manifests.append(info)
    return tuple(np.concatenate(arrays) for arrays in zip(*parts)), manifests


def train(x, net, fit, validation, config):
    name, objective, leaves, minimum, penalty = config
    width = len(FEATURES) if name == "reference" else len(ALL)
    def dataset(mask):
        rows = mask & np.isfinite(net)
        # Limit the effect of isolated extreme moves in the regression objective only.
        y = (net[rows] > 0).astype(int) if objective == "binary" else np.clip(net[rows], -120, 120)
        return lgb.Dataset(x[rows, :width], label=y, feature_name=list(ALL[:width]))
    params = dict(objective=objective, learning_rate=.05, num_leaves=leaves, min_data_in_leaf=minimum,
                  lambda_l2=penalty, num_threads=3, seed=42, deterministic=True, force_col_wise=True,
                  verbosity=-1)
    return lgb.train(params, dataset(fit), num_boost_round=200, valid_sets=[dataset(validation)],
                     callbacks=[lgb.early_stopping(20, verbose=False)])


def score(scores, threshold, day, symbol, minute):
    # Regression scores can be negative. Apply the threshold before the same cooldown.
    if not np.isfinite(scores).all() or not np.isfinite(threshold):
        raise ValueError("Missing model score")
    return selections((scores >= threshold).astype(float), day, symbol, minute, .5)


def metrics(y, active):
    priced = y[active & np.isfinite(y)]
    return dict(priced=int(priced.size), unpriced=int(active.sum()-priced.size),
                mean_net_bps=float(priced.mean()) if priced.size else None,
                win_rate=float((priced > 0).mean()) if priced.size else None)


def run(folder, out, venue):
    (x, net, day, symbol, minute), manifests = load_data(folder, venue)
    out.mkdir(parents=True, exist_ok=False)
    journal, results, available, predictions = [], [], [], []
    for first, fit, valid, test in folds(day):
        if any(set(symbol[mask & np.isfinite(net)]) != set(LISTINGS) for mask in (fit, valid, test)):
            raise ValueError(f"Insufficient priced listings at {first}")
        available.append(first)
        candidates = {}
        for config in MODELS:
            model = train(x, net, fit, valid, config)
            name = config[0]
            scores = model.predict(x[valid, :model.num_feature()], num_threads=3)
            for q in QUANTILES if name != "reference" else (.90,):
                key = f"{name}-{q}"
                threshold = float(np.quantile(scores, q))
                candidates[key] = (model, threshold)
                if name == "reference":
                    continue
                chosen = score(scores, threshold, day[valid], symbol[valid], minute[valid])
                journal.append(dict(config_id=key, fold=first, split="validation",
                                    threshold=threshold, rounds=model.current_iteration(),
                                    **metrics(net[valid], chosen)))
        winner = select_config(journal, available)
        result = dict(fold=first, train_end=max(day[fit]), valid_start=min(day[valid]), valid_end=max(day[valid]),
                      test_start=min(day[test]), test_end=max(day[test]), samples=int(test.sum()),
                      trading_days=len(np.unique(day[test])), config_id=winner)
        block = dict(day=day[test], symbol=symbol[test], minute=minute[test], net=net[test])
        for role, key in (("baseline", "reference-0.9"), ("candidate", winner)):
            model, cutoff = candidates[key]
            test_x = x[test, :model.num_feature()]
            scores = model.predict(test_x, num_threads=3)
            active = score(scores, cutoff, block["day"], block["symbol"], block["minute"])
            result[role] = dict(**metrics(block["net"], active), threshold=cutoff, rounds=model.current_iteration())
            block[role] = active
            block[role+"_score"] = scores
            if role == "candidate":
                path = out/f"{first}.txt"
                model.save_model(str(path))
                restored = lgb.Booster(model_file=str(path))
                np.testing.assert_allclose(restored.predict(test_x, num_threads=3), scores, atol=1e-12, rtol=0)
                result["model_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        print(venue, first, winner, result["candidate"], flush=True)
        predictions.append(block)
        results.append(result)
    full = {k: np.concatenate([r[k] for r in predictions]) for k in predictions[0]}
    np.savez_compressed(out/"predictions.npz", **full)
    earlier = full["day"] < "2026-10-01"
    walk = {k: metrics(full["net"], full[k] & earlier) for k in ("candidate", "baseline")}
    report = dict(venue=venue, provider="UPSTOX", diagnostic_only=True, order_authority=False, promoted=False,
                  features=ALL, mappings=MAPPING, broad=BROAD, raw=sum(m["counts"]["raw"] for m in manifests),
                  examples=len(net), source_sha256=[m["sha256"] for m in manifests],
                  model_grid=MODELS, validation_quantiles=QUANTILES, walk_forward=walk,
                  folds=results[:-1], final_audit=results[-1], trials=journal)
    (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
    print(venue, "walk", walk, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("venue", choices=("NSE", "BSE"))
    args = parser.parse_args()
    run(args.dataset, args.output/args.venue, args.venue)


if __name__ == "__main__":
    main()
