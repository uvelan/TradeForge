"""Offline walk-forward comparisons. The raw panel retains non-trades and unavailable labels."""
from collections import Counter
from math import sqrt
from statistics import fmean, stdev


def panel(data):
    rows = []
    for row in data["rows"]:
        signal = row["signal"]
        fill = row.get("trade") or row.get("counterfactual")
        side = signal["side"]
        # v1 assigns Unpriced only during settlement, after native admission.
        admitted = row["reason"] in (None, "Unpriced") and side is not None
        x = [signal[k] for k in ("move_bp", "range_bp", "volume_ratio", "break_bp")]
        rows.append(dict(day=row["day"], at=signal["at"], symbol=row["symbol"], reason=row["reason"],
                         until=fill["exit_ms"] if fill else None,
                         eligible=admitted or (side is not None and row["reason"] == "Portfolio concentration"),
                         native=admitted, sector=row.get("sector"), side=side,
                         x=x + [1 if side == "BUY" else -1 if side == "SELL" else 0],
                         y=fill["net"] if fill else None, stress=fill["stressed"] if fill else None,
                         cost=sum(fill["fees"].values()) + fill["slippage"] if fill else None,
                         turnover=(fill["entry"] + fill["exit"]) * fill["quantity"] if fill else None))
    return sorted(rows, key=lambda r: (r["at"], r["symbol"]))


def _score(rows, prediction, slots, native=False):
    if len(prediction) != len(rows):
        raise ValueError("Unaligned predictions")
    selected, sectors = [], {}
    for index in sorted(range(len(rows)), key=lambda i: (rows[i]["at"], -prediction[i], rows[i]["symbol"])):
        row = rows[index]
        used = sectors.setdefault(row["at"], set())
        if (row["native"] if native else prediction[index] > 0) and len(used) < slots and row["sector"] not in used:
            selected.append(row)
            used.add(row["sector"])
    unresolved = sum(r["y"] is None for r in selected)
    summary = dict(selected=len(selected), trades=len(selected) - unresolved, unresolved=unresolved)
    if unresolved:
        # An unavailable settlement still consumed the slot. Never backfill or
        # present a partial path as the portfolio result.
        return dict(summary, net_paise=None, stressed_paise=None, drawdown_paise=None,
                    turnover_paise=None, costs_paise=None, mae_paise=None,
                    mean_standard_error=None, stress_failed=None)

    settled = Counter()
    for row in selected:
        settled[row["until"]] += row["y"]
    net = high = drawdown = 0
    for at in sorted(settled):
        net += settled[at]
        high = max(high, net)
        drawdown = max(drawdown, high - net)
    outcomes = [r["y"] for r in selected]
    stressed = sum(r["stress"] for r in selected)
    errors = [abs(p-r["y"]) for p, r in zip(prediction, rows) if r["y"] is not None]
    return dict(summary, net_paise=net, stressed_paise=stressed,
                drawdown_paise=drawdown, turnover_paise=sum(r["turnover"] for r in selected),
                costs_paise=sum(r["cost"] for r in selected),
                mae_paise=fmean(errors) if errors and not native else None,
                mean_standard_error=stdev(outcomes)/sqrt(len(outcomes)) if len(outcomes)>1 else None,
                stress_failed=bool(selected) and stressed <= 0)


def compare(rows, slots=1, *, boosted_model=False):
    if slots < 1 or len({(r["at"], r["symbol"]) for r in rows}) != len(rows):
        raise ValueError("Invalid slots or duplicate opportunity")
    days = sorted({r["day"] for r in rows})
    eligible = sorted((r for r in rows if r["eligible"]), key=lambda r: (r["at"], r["symbol"]))
    priced = [r for r in eligible if r["y"] is not None]
    if any(r["until"] is None or r["until"] <= r["at"] for r in priced):
        raise ValueError("Invalid outcome clock")
    folds = []
    for day in days[-min(5, len(days)//2):] if len(days) >= 2 else []:
        train = [r for r in priced if r["day"] < day and None not in r["x"]]
        test = [r for r in eligible if r["day"] == day]
        missing = sum(r["y"] is None for r in test)
        fold = dict(day=day, train=len(train), support=len(test), missing=missing, seed=17, results={})
        folds.append(fold)
        if not train or not test:
            fold["status"] = "EMPTY"
            continue
        if max(r["until"] for r in train) >= min(r["at"] for r in test):
            raise ValueError("Leaked training outcome")
        if any(None in r["x"] for r in test):
            fold["status"] = "MISSING_FEATURES"
            continue
        # Fit an intercept and one slope on training movement only. Do not fit transforms on the test set.
        center = fmean(r["y"] for r in train)
        mean = fmean(r["x"][0] for r in train)
        ss = sum((r["x"][0] - mean)**2 for r in train)
        slope = sum((r["x"][0]-mean)*(r["y"]-center) for r in train) / ss if ss else 0
        fold["status"] = "CONSTANT" if not ss or len({r["y"] for r in train}) == 1 else "RESEARCH_ONLY"
        predictions = dict(native=[float(r["native"]) for r in test], no_action=[0]*len(test),
                           mean=[center]*len(test), linear=[center+slope*(r["x"][0]-mean) for r in test])
        if boosted_model:
            # benchmark computes test errors from every label. Withhold the full
            # fold if any are unavailable rather than silently ranking a subset.
            if missing:
                fold["benchmark_status"] = "WITHHELD_UNPRICED"
            elif len({r["day"] for r in train}) < 2:
                fold["benchmark_status"] = "INSUFFICIENT_HISTORY"
            else:
                from scripts.research_engines import benchmark
                result = benchmark(train + test)
                current = next(f for f in result["folds"] if f["day"] == day)
                boosted = {(p["at"], p["symbol"]): p["predicted_bp"] for p in current["ranking"]}
                predictions["xgboost"] = [boosted[r["at"], r["symbol"]] for r in test]
        for name, scores in predictions.items():
            fold["results"][name] = _score(test, scores, slots, native=name == "native")
    return dict(rows=len(rows), missing=sum(r["y"] is None for r in rows), priced_eligible=len(priced),
                unpriced_eligible=len(eligible) - len(priced),
                exclusions=dict(Counter(r["reason"] for r in rows if r["reason"] and r["reason"] != "Unpriced")),
                folds=folds, promotion="BLOCKED", order_authority=False)

if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(compare(json.load(sys.stdin), boosted_model=True), allow_nan=False))
