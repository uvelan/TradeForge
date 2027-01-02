"""Frozen, venue-specific gross and friction models for offline entry research."""

import json
from dataclasses import dataclass
from hashlib import sha256

import numpy as np

from scripts import boosting
from scripts import execution_learning as ml
from scripts import fx_retest_learning as fx
from scripts import india_signal_quality as cash
from scripts.fx_score_audit import ROUND_TRIP_CENTS, SLIP_PER_SIDE, STOP_POINTS

SCHEMA = "entry-components-v2"
OVERRUN = -(STOP_POINTS + SLIP_PER_SIDE + ROUND_TRIP_CENTS)


def features(venue):
    if venue == "FX":
        return (*fx.FEATURES, "prior_jump", "prior_widest")
    if venue in ("NSE", "BSE"):
        return (*cash.FEATURES, "prior_trend", "vwap_slope_prior")
    raise ValueError("Unknown venue")


def targets(venue):
    return ("gross", "cost", "fill", "overrun") if venue == "FX" else ("gross", "cost")


@dataclass(frozen=True)
class Forecast:
    gross: float
    cost: float
    fill: float
    overrun: float

    @property
    def value(self):
        return (self.gross - self.cost) * self.fill


def scope(venue, name):
    return f"{SCHEMA}/{venue}/{name}"


def estimate(models, x):
    raw = {name: model.predict(x, num_threads=1) for name, model in models.items()}
    if any(v.shape != (len(x),) or not np.isfinite(v).all() for v in raw.values()):
        raise ValueError("Invalid forecast")
    if (raw["cost"] < 0).any() or any(((raw[k] < 0) | (raw[k] > 1)).any() for k in ("fill", "overrun") if k in raw):
        raise ValueError("Invalid cost or probability")
    return [
        Forecast(*map(float, v))
        for v in zip(
            raw["gross"],
            raw["cost"],
            raw.get("fill", np.ones(len(x))),
            raw.get("overrun", np.zeros(len(x))),
            strict=True,
        )
    ]


def control_digest(symbols):
    if not symbols or not all(symbols) or not all(symbols.values()) or len(set(symbols.values())) != len(symbols):
        raise ValueError("Invalid control mapping")
    return sha256(json.dumps(symbols, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify_source(venue, rows):
    expected = ml.FX_STRICT if venue == "FX" else ml.CASH
    if rows and ml.policy(venue, rows) != expected:
        raise ValueError("Wrong entry execution policy")


def fit(folder, venue, rows, gross, validation, test, *, symbols=None):
    """Train on hypothetical fills before book locks. No test outcomes accepted."""
    names = features(venue)
    verify_source(venue, rows)
    if symbols is not None and (venue == "FX" or any(r.symbol not in symbols for r in rows)):
        raise ValueError("Training row outside control")
    x = ml.dataset(rows, names)
    train = ml.partition(rows, validation, test)
    actual = np.asarray([r.net for r in rows], dtype=float)
    prices = np.asarray(gross, dtype=float)
    priced = np.array([r.net is not None for r in rows])
    if (
        prices.shape != actual.shape
        or not np.isfinite(actual[priced]).all()
        or not np.isfinite(prices[priced]).all()
        or not np.isnan(prices[~priced]).all()
        or (prices[priced] < actual[priced]).any()
    ):
        raise ValueError("Inconsistent price labels")
    labels = dict(
        gross=prices, cost=prices - actual, fill=priced.astype(float), overrun=(actual < OVERRUN).astype(float)
    )
    folder.mkdir(exist_ok=False)
    info = dict(
        schema=SCHEMA,
        control_digest=control_digest(symbols) if symbols is not None else None,
        venue=venue,
        names=names,
        validation=validation,
        test=test,
        train=int(train.sum()),
        valid=int((~train).sum()),
        train_priced=int((train & priced).sum()),
        valid_priced=int((~train & priced).sum()),
        models={},
        diagnostic_only=True,
        order_authority=False,
    )
    models = {}
    for name in targets(venue):
        objective = "binary" if name in ("fill", "overrun") else "regression"
        datasets = []
        for part in (train, ~train):
            mask = part if name == "fill" else part & priced
            if mask.sum() < 100 or np.unique(labels[name][mask]).size < 2:
                raise ValueError(f"Insufficient {name} data")
            datasets.append(boosting.Dataset(x[mask], label=labels[name][mask], feature_name=list(names)))
        params = dict(
            objective=objective,
            learning_rate=0.05,
            num_leaves=7,
            min_data_in_leaf=60 if venue == "FX" else 300,
            lambda_l2=20.0,
            num_threads=2,
            seed=42,
        )
        model = boosting.train(params, *datasets, 100, patience=12)
        path = folder / f"{name}.ubj"
        digest = model.save_model(path, scope=scope(venue, name))
        restored = boosting.load(path, digest, scope=scope(venue, name))
        np.testing.assert_array_equal(
            restored.predict(x[~train], num_threads=1), model.predict(x[~train], num_threads=1)
        )
        models[name] = restored
        info["models"][name] = dict(sha256=digest, rounds=model.current_iteration())
    valid = estimate(models, x[~train])
    info["cutoff"] = float(np.quantile([f.value for f in valid], 0.99))
    info["tail_cap"] = float(np.quantile([f.overrun for f in valid], 0.75)) if venue == "FX" else 0.0
    info["positive"] = sum(f.value > 0 for f in valid)
    raw = json.dumps(info, allow_nan=False, indent=2).encode()
    with (folder / "manifest.json").open("xb") as stream:
        stream.write(raw)
    return sha256(raw).hexdigest()


class Predictor:
    def __init__(self, folder, venue, digest):
        raw = (folder / "manifest.json").read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Changed manifest")
        meta = json.loads(raw)
        ml.boundaries(meta["validation"], meta["test"])
        names = features(venue)
        if (
            meta["schema"] != SCHEMA
            or meta["venue"] != venue
            or meta["names"] != list(names)
            or set(meta["models"]) != set(targets(venue))
            or meta["diagnostic_only"] is not True
            or meta["order_authority"] is not False
            or not np.isfinite(meta["cutoff"])
            or not 0 <= meta["tail_cap"] <= 1
        ):
            raise ValueError("Incompatible model")
        self.meta = meta
        self.models = {}
        for name, item in meta["models"].items():
            model = boosting.load(folder / f"{name}.ubj", item["sha256"], scope=scope(venue, name))
            expected = "binary" if name in ("fill", "overrun") else "regression"
            if model.feature_name() != list(names) or model.objective != expected:
                raise ValueError("Changed targets")
            self.models[name] = model

    def predict(self, venue, rows):
        if venue != self.meta["venue"] or any(r.day < self.meta["test"] for r in rows):
            raise ValueError("Wrong market or pre-test date")
        verify_source(venue, rows)
        return estimate(self.models, ml.dataset(rows, features(venue))) if rows else []


def decision(meta, eligible, f):
    if (
        not np.isfinite([f.gross, f.cost, f.fill, f.overrun, f.value, meta["cutoff"], meta["tail_cap"]]).all()
        or f.cost < 0
        or not 0 <= f.fill <= 1
        or not 0 <= f.overrun <= 1
        or not 0 <= meta["tail_cap"] <= 1
    ):
        raise ValueError("Invalid decision inputs")
    if not eligible:
        return "structure"
    if f.value <= 0:
        return "nonpositive"
    if f.value < meta["cutoff"]:
        return "percentile"
    if f.overrun > meta["tail_cap"]:
        return "tail"
    return "selected"
