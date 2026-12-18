"""Offline diagnostics only. No order interface, policy mutation or P&L attribution."""
from bisect import bisect_left
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date
from itertools import groupby
from math import exp, log, sqrt
from statistics import fmean

import numpy as np

from .midnight_execution import simulate
from .midnight_liquidity import flow_features
from .midnight_market import stamp
from .midnight_policy import position_size


def level_path(q, side, plan, start_ms, close_ms):
    """Price path only, ignoring cancellation. Preserve tick order even within a millisecond."""
    a, b = q[:, 0].searchsorted([start_ms, close_ms])
    ticks = q[a:b]
    result = dict(touch_ms=None, first_level=None, level_ms=None, miss_points=None)
    if not len(ticks) or "entry" not in plan:
        return result
    buy = side == "long"
    sign = 1 if buy else -1
    distance = sign * (ticks[:, 2 if buy else 1] - plan["entry"])
    hits = np.flatnonzero(distance <= 0)
    if not len(hits):
        return dict(result, miss_points=int(distance.min()))
    path = ticks[hits[0]:]
    result["touch_ms"] = int(path[0, 0])
    if "target" not in plan:
        return result
    prices = path[:, 1 if buy else 2]
    stop = sign * (prices - plan["stop"]) <= 0
    exits = np.flatnonzero(stop | (sign * (prices - plan["target"]) >= 0))
    if len(exits):
        i = exits[0]
        result.update(first_level="STOP" if stop[i] else "TARGET", level_ms=int(path[i, 0]))
    return result


def eligible(gates, p, side, cfg):
    """Only study signal rejections with an otherwise intact execution plan."""
    required = {"bias", "volume", "displacement", "plan", "calendar", "spread", "invalidation",
                "reaction", "sweep"}
    supported = {"bias": {"MISSING_OR_CONFLICTING_BIAS"},
                 "volume": {"VOLUME_NOT_ABOVE_MEDIAN", "VOLUME_NOT_ABOVE_SLOT_MEDIAN"},
                 "displacement": {"NO_DISPLACEMENT"}}
    failed = {k for k, v in gates.items() if v != "PASS"}
    if (side not in ("long", "short") or not required <= gates.keys()
            or not failed or any(gates[k] not in supported.get(k, ()) for k in failed)
            or not {"risk", "entry", "stop", "target", "spread_risk", "size", "planned_R"} <= p.keys()):
        return False
    sign = 1 if side == "long" else -1
    risk = p.get("risk", 0)
    return (0 < risk <= cfg["maximum_risk_points"] and p.get("target") is not None
            and sign * (p["entry"] - p["stop"]) == risk
            and p["planned_R"] == sign * (p["target"] - p["entry"]) / risk
            and cfg["minimum_R"] <= sign * (p["target"] - p["entry"]) / risk <= cfg["target_cap_R"]
            and 0 <= p["spread_risk"] <= cfg["spread_max_risk_fraction"]
            and p["size"] == position_size(risk, cfg)
            and p["size"]["units"] >= cfg["minimum_units"]
            and p["size"]["risk_usd"] <= cfg["risk_fraction"] * cfg["equity_usd"])


def shadow(case, q, minutes, close, rules, calendar):
    """What if the signal had qualified in isolation? Keep all execution-time checks."""
    cfg = rules["variants"]["adaptive"]
    event = case["events"][-1]
    quote = case.get("decision_quote")
    if (event["state"] != "rejected" or calendar is None or not quote
            or event.get("reason") not in {v for v in case["gates"].values() if v != "PASS"}
            or not eligible(case["gates"], case["plan"], case["branch"], cfg)):
        return None
    # The simulator assumes a qualified order. Recheck the captured bid/ask and timestamp.
    spread = quote["ask"] - quote["bid"]
    if (not 0 <= case["decision"] * 1000 - quote["ms"] <= cfg["quote_max_age_ms"]
            or quote["bid"] <= 0 or not 0 <= spread <= cfg["spread_max_points"]
            or spread != quote["spread"] or spread / case["plan"]["risk"] != case["plan"]["spread_risk"]):
        return None
    trial = deepcopy(case)
    trial["events"] = [dict(at=case["decision"], state="qualified")]
    simulate([trial], q, minutes, close, close + 60, rules, cfg, calendar)
    last = trial["events"][-1]
    return dict(state=last["state"], reason=last.get("reason"), ms=last.get("ms"),
                filled_ms=next((e["ms"] for e in trial["events"] if e["state"] == "filled"), None),
                net_r=last.get("net_R"))


def _features(row, label, prior):
    # Center the fixed-range, decision-time features of midnight_continuation.
    coords = row["coords"]
    selected = coords[5:] if label == "touch" else coords[:5]
    return np.array([1, 2 * prior - 1, *(2 * x - 1 for x in selected)])


def outcome(trial, levels):
    """A hypothetical price crossing can never override the execution result."""
    if trial is None:
        return "NOT_SIMULATED"
    if trial["state"] == "closed":
        return "CLOSED"
    if trial["state"] not in ("unfilled", "invalidated"):
        return "UNRESOLVED"
    if levels["touch_ms"] is None:
        return "UNTOUCHED" if levels["miss_points"] is not None else "UNOBSERVED"
    if levels["touch_ms"] > trial["ms"]:
        return "TOUCH_AFTER_CANCEL"
    return "TOUCH_BLOCKED"


def _quote_features(coords):
    # Both distance and activity are capped at source. Restore their units up to
    # those caps. The logarithm gives more resolution close to the limit.
    risk, ticks, age, spread, distance = coords[4:]
    return np.array([1, np.log1p(200 * risk * distance) - 3,
                     np.log1p(120 * ticks) - 4, distance, age, spread])


def _fit_touch(x, y, weights):
    """Regularized logistic regression with one unit of evidence per NY day."""
    penalty = np.diag([0.1] + [2] * (x.shape[1] - 1))
    coef = np.zeros(x.shape[1])
    for _ in range(12):
        p = 1 / (1 + np.exp(-np.clip(x @ coef, -40, 40)))
        curvature = (x.T * (p * (1 - p) * weights)) @ x + penalty
        gradient = x.T @ (weights * (p - y)) + penalty @ coef
        step = np.linalg.solve(curvature, gradient)
        coef -= step
        if np.max(np.abs(step)) < 1e-6:
            return coef
    return None  # Fall back to the existing estimate if the fit did not converge.


def _session_day(key, decision):
    """Lexicographic ordering is chronological only for canonical NY date keys."""
    day = date.fromisoformat(key)
    if (str(day) != key or type(decision) is not int or decision % 180
            or not stamp(day, 2) <= decision < stamp(day, 5)):
        raise ValueError("Invalid New York decision time")
    return day


def touch_forecasts(population, targets, *, flow=None, use_reach=False):
    """One broker and pair per call. No label on the prediction day is visible."""
    seen = set()
    for r in population:
        day = _session_day(r.day, r.decision)
        if (r.decision in seen or not r.decision <= r.resolved <= stamp(day, 5)
                or type(r.touch) is not bool or len(r.coords) != 9 or not all(0 <= v <= 1 for v in r.coords)):
            raise ValueError("Invalid quote training observation")
        seen.add(r.decision)
    for row in targets:
        _session_day(row["day"], row["decision"])
    ordered = sorted(population, key=lambda r: r.day)
    counts = Counter(r.day for r in ordered)
    dates = sorted(counts)
    if len(dates) < 20:
        return [None] * len(targets)

    def features(coords, decision):
        if flow is None:
            return _quote_features(coords)
        return flow_features(coords, flow[decision], use_reach=use_reach)

    x = np.array([features(r.coords, r.decision) for r in ordered])
    y = np.array([r.touch for r in ordered], dtype=float)
    weights = np.array([1 / counts[r.day] for r in ordered])
    days = [r.day for r in ordered]
    result = []
    fits = {}
    for row in targets:
        day = row["day"]
        n = bisect_left(days, day)
        if n not in fits:
            fits[n] = (_fit_touch(x[:n], y[:n], weights[:n])
                       if bisect_left(dates, day) >= 20 else None)
        coef = fits[n]
        if coef is None:
            result.append(None)
        else:
            logit = np.clip(features(row["coords"], row["decision"]) @ coef, -40, 40)
            result.append(float(1 / (1 + np.exp(-logit))))
    return result


def _scores(records):
    names = ("existing", "previous", "adaptive")

    def calibration(examples):
        rates = dict(count=len(examples), hits=sum(e[0] for e in examples))
        if examples:
            for i, name in enumerate(("observed", *names)):
                rates[name] = fmean(e[i] for e in examples)
            rates["brier"] = {name: fmean((e[i] - e[0])**2 for e in examples)
                              for i, name in enumerate(names, start=1)}
        return rates

    def by_day(single):
        days = [r for r in records if (len(r["examples"]) == 1) == single]
        return dict(days=len(days), brier={name: fmean(r[name] for r in days) if days else None
                                          for name in names})

    examples = [e for day in records for e in day["examples"]]
    return dict(scored_days=len(records),
                first=records[0]["day"] if records else None,
                last=records[-1]["day"] if records else None,
                per_setup=calibration(examples),
                single_setup_days=by_day(True), multiple_setup_days=by_day(False),
                within_two_points=calibration([e for e in examples if e[-1] <= 2]),
                brier={name: fmean(r[name] for r in records) if records else None for name in names},
                previous_switches=sum(a["used"] != b["used"] for a, b in zip(records, records[1:])),
                mean_weight=fmean(r["weight"] for r in records) if records else None)


class _Overprediction:
    """Discount past signed errors by scored day. Never inflate the input odds."""
    decay = 0.5 ** (1 / 20)

    def __init__(self):
        self.error = self.information = 0.0

    def correct(self, p):
        # A one-step logistic intercept estimate with a noise allowance.
        # Ignore small deviations and never cut the odds by more than half.
        shift = (self.error + sqrt(self.information)) / (1 + self.information)
        if shift >= 0:
            return p
        odds_scale = exp(max(-log(2), shift))
        return (p * odds_scale) / (1 - p + p * odds_scale)

    def update(self, errors, information):
        self.error = self.decay * self.error + errors
        self.information = self.decay * self.information + information


def learn(rows, *, validation_start="2026-01-01"):
    """Compare the previous ridge switch and a continuously weighted touch forecast.

    Historical labels from a day are applied only after every forecast for
    that day. The validation boundary affects reporting only.
    """
    groups = defaultdict(list)
    seen = set()
    output = [{} for _ in rows]
    for i, r in enumerate(rows):
        day = _session_day(r["day"], r["decision"])
        key = r["broker"], r["symbol"]
        identity = (*key, day, r["case"])
        if (identity in seen or not r["decision"] <= r["resolved"] <= stamp(day, 5)
                or len(r["coords"]) != 9 or not all(0 <= x <= 1 for x in r["coords"])
                or type(r["touch"]) is not bool
                or (type(r["continuation"]) is not bool if r["touch"] else r["continuation"] is not None)):
            raise ValueError("Duplicate, invalid or unresolved rejection label")
        seen.add(identity)
        groups[key].append(i)
    metrics = []
    for (broker, symbol), indices in sorted(groups.items()):
        def session(i):
            return rows[i]["day"]

        for label in ("touch", "continuation"):
            width = 6 if label == "touch" else 7
            gram = np.eye(width) * 10
            residual = np.zeros(width)
            history = []
            correction = _Overprediction()
            previous_advantage = 0.0
            cross, square = 0.0, 1.0  # Penalize departure from the existing model.
            days = 0
            for day, batch in groupby(sorted(indices, key=session), session):
                # Reproduce the old switch as a comparator only.
                weights = np.linalg.solve(gram, residual)
                use = len(history) >= 20 and previous_advantage > 0
                weight = min(1.0, max(0.0, cross / square))
                train = []
                daily = defaultdict(list)
                examples = []
                for i in batch:
                    row = rows[i]
                    prior = row["baseline"][label]
                    result = output[i][label] = dict(days=days, baseline=prior, probability=None, calibrated=False)
                    if prior is None:
                        continue
                    if not 0 <= prior <= 1:
                        raise ValueError("Invalid prior probability")
                    x = _features(row, label, prior)
                    adjusted = float(np.clip(prior + weights @ x, 0, 1))
                    previous = adjusted if use else prior
                    candidate = row.get("liquidity") if label == "touch" else None
                    if candidate is not None and not 0 <= candidate <= 1:
                        raise ValueError("Invalid liquidity probability")
                    delta = candidate - prior if candidate is not None else 0.0
                    forecast = prior + weight * delta
                    ceiling = row.get("touch_ceiling") if label == "touch" else None
                    if days >= 20 and ceiling is not None:
                        if not 0 <= ceiling <= 1:
                            raise ValueError("Invalid touch ceiling")
                        result["unrestricted"] = forecast
                        result["capped"] = min(forecast, ceiling)
                        forecast = correction.correct(result["capped"])
                    if days >= 20:
                        result.update(probability=forecast, calibrated=bool(weight and candidate is not None),
                                      weight=weight, previous=previous, candidate=candidate)
                    y = row[label]
                    if y is None:  # No usable touch, no continuation outcome.
                        continue
                    train.append((x, y - prior))
                    if days >= 20:
                        if ceiling is not None:
                            # Learn from the uncorrected error to avoid feedback.
                            p = result["capped"]
                            daily["error"].append(y - p)
                            daily["information"].append(p * (1 - p))
                        points = round(200 * row["coords"][4] * row["coords"][8])
                        examples.append((y, prior, previous, forecast, points))
                        daily["existing"].append((prior - y)**2)
                        daily["adjusted"].append((adjusted - y)**2)
                        daily["previous"].append((previous - y)**2)
                        daily["adaptive"].append((forecast - y)**2)
                        daily["cross"].append(delta * (y - prior))
                        daily["square"].append(delta**2)
                if train:
                    days += 1
                    for x, error in train:
                        gram += np.outer(x, x) / len(train)
                        residual += x * error / len(train)
                if daily:
                    scores = {k: fmean(v) for k, v in daily.items()}
                    if "error" in scores:
                        correction.update(scores["error"], scores["information"])
                    previous_advantage += scores["existing"] - scores["adjusted"]
                    # Solve the bounded least-squares blend using earlier scores.
                    cross += scores["cross"]
                    square += scores["square"]
                    history.append(dict(day=day, used=use, weight=weight, examples=examples, **scores))
            metrics.append(dict(broker=broker, symbol=symbol, label=label, days=days,
                                development=_scores([r for r in history if r["day"] < validation_start]),
                                validation=_scores([r for r in history if r["day"] >= validation_start]),
                                **_scores(history)))
    return output, metrics
