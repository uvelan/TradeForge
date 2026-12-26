"""Shared CPU tree training and hash-bound UBJSON artifacts for offline research."""
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import numpy as np
import xgboost as xgb

from scripts.fx_ranking import MinuteRanking

FORMAT = "xgboost-ubj-v1"
VERSION = xgb.__version__
MAX_BYTES = 64 * 1024 * 1024
OBJECTIVES = {"binary": "binary:logistic", "regression": "reg:squarederror",
              "multiclass": "multi:softprob", "huber": "reg:squarederror",
              "lambdarank": "reg:squarederror"}


class Dataset:
    def __init__(self, x, label, *, feature_name=None, categorical_feature=(),
                 reference=None, weight=None, group=None):
        self.x, self.y, self.weights, self.groups = x, np.asarray(label), weight, group
        if reference is None:
            self.names = list(feature_name)
            self.types = ["c" if k in categorical_feature else "q" for k in self.names]
        else:
            self.names, self.types = reference.names, reference.types

    def matrix(self, threads):
        # Ranking groups belong to the custom objective. XGBoost's native group
        # metadata would reinterpret per-row weights as one weight per minute.
        return xgb.DMatrix(self.x, label=self.y, feature_names=self.names, feature_types=self.types,
                           weight=self.weights if self.groups is None else None, nthread=threads)


def huber(residual, cutoff, weights):
    # Clipped gradient with unit curvature, including outside the quadratic region.
    return np.clip(residual, -cutoff, cutoff) * weights, np.ones_like(residual) * weights


class _Progress(xgb.callback.TrainingCallback):
    def __init__(self, report):
        self.report = report

    def after_iteration(self, model, epoch, evals_log):
        self.report(epoch, next(iter(evals_log["valid"].values()))[-1])
        return False


def train(params, training, valid, rounds, *, patience=20, report=None):
    task = params["objective"]
    threads = params["num_threads"]
    if training.names != valid.names or training.types != valid.types:
        raise ValueError("Validation schema changed")
    # XGBoost constrains the sum of Hessians. Use the initial per-row curvature
    # for classification and the normalized pair scale for ranking.
    scale = {"binary": .25, "multiclass": .32, "lambdarank": .05}.get(task, 1.)
    config = dict(objective=OBJECTIVES[task], tree_method="hist", device="cpu", nthread=threads,
                  seed=params["seed"], learning_rate=params["learning_rate"],
                  max_bin=params.get("max_bin", 255), grow_policy="lossguide", max_depth=0,
                  max_leaves=params["num_leaves"], reg_lambda=params.get("lambda_l2", 0.),
                  min_child_weight=scale * params["min_data_in_leaf"])
    objective = metric = None
    if task == "multiclass":
        config.update(num_class=params["num_class"], eval_metric="mlogloss")
    elif task == "binary":
        config.update(eval_metric="logloss", base_score=float(np.clip(training.y.mean(), 1e-6, 1-1e-6)))
    elif task == "lambdarank":
        config.update(disable_default_eval_metric=1, base_score=0.)
        objective = MinuteRanking(training.y, training.groups, training.weights).gradients
        metric = MinuteRanking(valid.y, valid.groups).ndcg
    elif task == "huber":
        weights = training.weights if training.weights is not None else 1.
        config.update(base_score=float(np.average(training.y, weights=training.weights)))

        def objective(pred, data):
            return huber(pred - data.get_label(), params["alpha"], weights)

    booster = xgb.train(config, training.matrix(threads), num_boost_round=rounds,
                        evals=[(valid.matrix(threads), "valid")], obj=objective,
                        custom_metric=metric, maximize=task == "lambdarank",
                        early_stopping_rounds=patience, verbose_eval=False,
                        callbacks=[_Progress(report)] if report else [])
    booster = booster[:booster.best_iteration + 1]
    booster.set_attr(tf_format=FORMAT, tf_task=task, tf_version=VERSION,
                     tf_parameters=json.dumps(config, sort_keys=True))
    return Model(booster)


class Model:
    def __init__(self, booster):
        self.booster = booster
        self.objective = booster.attr("tf_task")

    def feature_name(self):
        return self.booster.feature_names

    def num_feature(self):
        return self.booster.num_features()

    def current_iteration(self):
        return self.booster.num_boosted_rounds()

    def predict(self, x, *, num_threads):
        values = np.asarray(x)
        data = xgb.DMatrix(values, feature_names=self.feature_name(),
                           feature_types=self.booster.feature_types, nthread=num_threads)
        scores = self.booster.predict(data)
        if not np.isfinite(scores).all():
            raise ValueError("Nonfinite model predictions")
        return scores.astype(float)

    def save_model(self, path, *, scope="standalone"):
        path = Path(path)
        if path.suffix != ".ubj" or not scope:
            raise ValueError("Expected a UBJSON model path")
        self.booster.set_attr(tf_file=path.name, tf_scope=scope)
        raw = self.booster.save_raw(raw_format="ubj")
        if len(raw) > MAX_BYTES:
            raise ValueError("Model too large")
        tmp = path.with_suffix("." + uuid4().hex)
        try:
            tmp.write_bytes(raw)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return sha256(raw).hexdigest()


def load(path, expected_sha256, *, scope="standalone"):
    """Only load a verified snapshot from a trusted TradeForge run directory."""
    path = Path(path)
    if (path.suffix != ".ubj" or not scope or not path.is_file() or path.is_symlink()
            or path.resolve() != Path(os.path.abspath(path)) or path.stat().st_nlink != 1):
        raise ValueError("Verified XGBoost artifact required. Retrain this model.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or sha256(raw).hexdigest() != expected_sha256 or not raw.startswith(b"{L"):
        raise ValueError("Invalid UBJSON model or checksum mismatch")
    booster = xgb.Booster(params={"nthread": 1})
    booster.load_model(bytearray(raw))
    task = booster.attr("tf_task")
    native = json.loads(booster.save_config())["learner"]["objective"]["name"]
    if (booster.attr("tf_format") != FORMAT or booster.attr("tf_version") != VERSION
            or booster.attr("tf_file") != path.name or booster.attr("tf_scope") != scope
            or OBJECTIVES.get(task) != native or not booster.feature_names):
        raise ValueError("Incompatible XGBoost model")
    return Model(booster)
