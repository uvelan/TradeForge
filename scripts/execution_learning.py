"""Private offline model fitting. The test API consumes frozen, earlier studies only."""

import json
from dataclasses import dataclass
from datetime import date

import numpy as np

from scripts import boosting


@dataclass(frozen=True, slots=True)
class Event:
    day: str
    symbol: str
    minute: int
    features: tuple
    quality: bool
    net: float | None
    end: int | None = None
    at: int | None = None


def dataset(rows, names):
    if not rows or len(names) != len(set(names)):
        raise ValueError("Empty data or duplicate inputs")
    keys = {(r.day, r.symbol, r.minute) for r in rows}
    if len(keys) != len(rows):
        raise ValueError("Duplicate signal")
    for d in {r.day for r in rows}:
        if date.fromisoformat(d).isoformat() != d:
            raise ValueError("Noncanonical date")
    x = np.asarray([r.features for r in rows], dtype=np.float32)
    if x.shape != (len(rows), len(names)) or not np.isfinite(x).all():
        raise ValueError("Invalid features")
    return x


def boundaries(validation, test):
    if any(type(d) is not str or date.fromisoformat(d).isoformat() != d for d in (validation, test)):
        raise ValueError("Noncanonical date")
    if validation >= test:
        raise ValueError("Overlapping dates")


def partition(rows, validation, test):
    boundaries(validation, test)
    if any(date.fromisoformat(d).isoformat() != d for d in {r.day for r in rows}):
        raise ValueError("Noncanonical row date")
    days = np.array([r.day for r in rows])
    if not (days < test).all() or not (days < validation).any() or not (days >= validation).any():
        raise ValueError("Missing partition or test leakage")
    return days < validation


def fit(folder, venue, rows, names, validation, test):
    """Fit conditional net on priced executions. FX also learns P(fill | setup)."""
    if venue not in ("NSE", "BSE", "FX"):
        raise ValueError("Unknown venue")
    x = dataset(rows, names)
    train = partition(rows, validation, test)
    filled = np.array([r.net is not None for r in rows])
    y = np.asarray([r.net for r in rows], dtype=float)
    if not np.isfinite(y[filled]).all():
        raise ValueError("Nonfinite label")
    folder.mkdir(exist_ok=False)
    meta = dict(
        venue=venue,
        features=list(names),
        validation=validation,
        test=test,
        diagnostic_only=True,
        order_authority=False,
        models={},
        train=int(train.sum()),
        valid=int((~train).sum()),
        train_fills=int((train & filled).sum()),
        valid_fills=int((~train & filled).sum()),
    )
    estimates = {}
    for target in ("return", "fill") if venue == "FX" else ("return",):
        use = filled if target == "return" else np.ones(len(y), dtype=bool)
        labels = y if target == "return" else filled.astype(float)

        def data(mask, use=use, labels=labels):
            take = mask & use
            if take.sum() < 100 or np.unique(labels[take]).size < 2:
                raise ValueError("Insufficient outcomes")
            return boosting.Dataset(x[take], label=labels[take], feature_name=list(names))

        objective = "regression" if target == "return" else "binary"
        params = dict(
            objective=objective,
            learning_rate=0.05,
            num_leaves=7,
            min_data_in_leaf=60 if venue == "FX" else 300,
            lambda_l2=20.0,
            num_threads=2,
            seed=42,
        )
        model = boosting.train(params, data(train), data(~train), 100, patience=12)
        file = folder / (target + ".ubj")
        scope = f"execution-v1/{venue}/{target}"
        digest = model.save_model(file, scope=scope)
        restored = boosting.load(file, digest, scope=scope)
        valid = restored.predict(x[~train], num_threads=1)
        np.testing.assert_array_equal(valid, model.predict(x[~train], num_threads=1))
        meta["models"][target] = dict(sha256=digest, rounds=model.current_iteration())
        estimates[target] = valid
    score = estimates["return"] * estimates.get("fill", 1.0)
    meta["p99"] = float(np.quantile(score, 0.99))
    meta["valid_max"] = float(score.max())
    meta["valid_positive"] = int((score > 0).sum())
    with (folder / "manifest.json").open("x") as f:
        json.dump(meta, f, allow_nan=False, indent=2)
    return meta


def predict(folder, venue, rows, names):
    meta = json.loads((folder / "manifest.json").read_bytes())
    boundaries(meta["validation"], meta["test"])
    if (
        meta["venue"] != venue
        or meta["features"] != list(names)
        or meta["order_authority"] is not False
        or meta["diagnostic_only"] is not True
        or not np.isfinite(meta["p99"])
        or any(r.day < meta["test"] for r in rows)
    ):
        raise ValueError("Incompatible period or model")
    x = dataset(rows, names)
    score = np.ones(len(rows))
    for target in ("return", "fill") if venue == "FX" else ("return",):
        model = boosting.load(
            folder / (target + ".ubj"), meta["models"][target]["sha256"], scope=f"execution-v1/{venue}/{target}"
        )
        expected = "regression" if target == "return" else "binary"
        if model.feature_name() != list(names) or model.objective != expected:
            raise ValueError("Changed features or target")
        score *= model.predict(x, num_threads=1)
    quality = np.array([r.quality for r in rows], dtype=bool)
    selected = quality & (score > 0) & (score >= meta["p99"])
    return score, selected
