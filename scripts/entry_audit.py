"""Reconcile the frozen entry pipeline's decision flow and component predictions."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean

from scripts.entry_forecast import OVERRUN, SCHEMA
from scripts.india_protection import CAP_PAISE


def key(row):
    return row["day"], row["symbol"], row["minute"]


def verify_decisions(result, folder):
    from scripts.entry_forecast import Predictor, decision, features
    from scripts.execution_learning import Event

    venue = result["venue"]
    model = Predictor(folder, venue, result["manifest_digest"])
    decisions = result["decisions"]
    rows = [Event(*key(r), tuple(r["features"]), True, None) for r in decisions]
    expected = model.predict(venue, rows)
    for row, f in zip(decisions, expected, strict=True):
        values = row["features"]
        if venue == "FX":
            from scripts.fx_entry_pipeline import regime
            from scripts.fx_gross_study import choices

            state = regime(values)
            if state != row["state"] or "resume" not in choices(values[:-2], True):
                raise ValueError("Changed FX context")
            allowed = state == "trend"
            fields = vars(f)
        else:
            from scripts.india_entry_pipeline import structure

            allowed = structure(venue, dict(zip(features(venue), values, strict=True)))
            fields = {"gross": f.gross, "cost": f.cost}
        if (
            any(row[k] != v for k, v in fields.items())
            or row["expected"] != f.value
            or row["reason"] != decision(model.meta, allowed, f)
        ):
            raise ValueError("Changed decision or forecast")


def admission(arm, trade, index):
    f = index.get(key(trade))
    if (
        f is None
        or (arm == "model" and (f["reason"] != "selected" or f["expected"] <= 0))
        or (arm == "filtered" and f["reason"] == "structure")
    ):
        raise ValueError("Unexpected admission")
    return f


def cash_checks(venue, book, ts, count):
    from scripts.india_cost_study import cost

    outstanding = book["unresolved"]
    records = ts + ([outstanding] if outstanding else [])
    blocked = book["blocked"]
    if (
        len(records) + sum(blocked.values()) != count
        or any(v < 0 for v in blocked.values())
        or len({t["day"] for t in records}) != len(records)
        or book["closed"] != len(ts)
    ):
        raise ValueError("Unreconciled daily attempts")
    if [r["day"] for r in records] != sorted(r["day"] for r in records):
        raise ValueError("Out-of-order cash entries")
    losses = peak = 0
    for t in records:
        buy = t["buy"]
        commitment = losses + buy + cost(venue, buy, buy)
        if t["commitment"] != commitment or commitment > CAP_PAISE:
            raise ValueError("Changed commitment")
        peak = max(peak, commitment)
        if t is not outstanding:
            if t["fees"] != cost(venue, buy, t["sell"]) or t["net"] != t["sell"] - buy - t["fees"]:
                raise ValueError("Changed cash costs")
            losses += max(0, -t["net"])
    if losses != book["losses"] or peak != book["peak"] or losses > CAP_PAISE:
        raise ValueError("Changed loss or peak")


def audit(result, folder):
    if (
        result["stage"] != "evaluate"
        or result["schema"] != SCHEMA
        or result["order_authority"] is not False
        or result["diagnostic_only"] is not True
        or result["venue"] not in ("NSE", "BSE", "FX")
    ):
        raise ValueError("Unexpected study")
    fx = result["venue"] == "FX"
    delays = ("250", "500", "1000") if fx else ("2", "5")
    arms = {"model", "filtered", "reference"} if fx else {"model", "filtered", "reference", "narrow"}
    decisions = result["decisions"]
    verify_decisions(result, folder)
    index = {key(r): r for r in decisions}
    reasons = Counter(r["reason"] for r in decisions)
    if (
        len(index) != len(decisions)
        or reasons != Counter(result["reasons"])
        or set(reasons) - {"nonpositive", "structure", "percentile", "tail", "selected"}
        or result["signals"].get("reference", 0) != len(index)
        or result["signals"].get("filtered", 0) != len(index) - reasons["structure"]
        or result["signals"].get("model", 0) != reasons["selected"]
    ):
        raise ValueError("Unreconciled decisions")
    observations = []
    incomplete = []
    for delay in delays:
        books = result["books"][delay]
        ledgers = result["trades"][delay]
        if set(books) != arms or set(ledgers) != arms:
            raise ValueError("Missing book")
        for arm, b in books.items():
            ts = ledgers[arm]
            if not fx and (b["unresolved"] or not b["complete"]):
                incomplete.append([delay, arm])
            if (
                b.get("fills", b.get("closed")) != len(ts)
                or sum(t["gross"] for t in ts) != b["gross"]
                or sum(t["net"] for t in ts) != b["net"]
                or len({key(t) for t in ts}) != len(ts)
            ):
                raise ValueError("Unreconciled ledger")
            for field in ("fees", "slip", "spread"):
                values = [t.get(field, 0) for t in ts]
                if min(values, default=0) < 0 or sum(values) != b.get(field, 0):
                    raise ValueError("Inconsistent component costs")
            if not fx:
                cash_checks(result["venue"], b, ts, result["signals"].get(arm, 0))
                if b["unresolved"] and arm != "narrow":
                    admission(arm, b["unresolved"], index)
                if b["complete"] != (not (b["unresolved"] or books["reference"]["unresolved"])):
                    raise ValueError("Inconsistent completion")
            seen = set()
            for t in ts:
                if t["gross"] - t["slip"] - t["fees"] - t.get("spread", 0) != t["net"]:
                    raise ValueError("Inconsistent execution costs")
                if not fx:
                    if t["day"] in seen or t["commitment"] > CAP_PAISE or t["exit"] < t["minute"] + 16:
                        raise ValueError("Invalid cash execution")
                    seen.add(t["day"])
                if arm == "narrow":
                    continue
                f = admission(arm, t, index)
                if arm == "reference" and delay == delays[0]:
                    observations.append((f, t))
    errors = {}
    if observations:
        for component in ("gross", "cost"):
            values = [
                (f[component], t["gross"] if component == "gross" else t["gross"] - t["net"]) for f, t in observations
            ]
            errors[component] = dict(
                predicted=mean(p for p, _ in values),
                observed=mean(y for _, y in values),
                mae=mean(abs(p - y) for p, y in values),
            )
        if fx:
            errors["overrun"] = dict(
                predicted=mean(f["overrun"] for f, t in observations),
                observed=mean(t["net"] < OVERRUN for f, t in observations),
            )
    return dict(
        venue=result["venue"],
        units="USD cents" if fx else "paise",
        diagnostic_only=True,
        order_authority=False,
        incomplete=incomplete,
        coverage=dict(Counter(result["coverage"].values()))
        if fx
        else {
            k: result["coverage"][k]
            for k in ("expected", "missing", "priced", "supported", "test_quarantined", "warmup_quarantined")
        },
        signals=result["signals"],
        reasons=reasons,
        reference_fills=len(observations),
        positive=sum(f["expected"] > 0 for f in decisions),
        best=max((f["expected"] for f in decisions), default=None),
        conditional_on_reference_fills=errors,
        books=result["books"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("models", type=Path)
    args = parser.parse_args()
    report = audit(json.loads(args.result.read_bytes()), args.models)
    payload = json.dumps(report, allow_nan=False, indent=2)
    with args.output.open("x", encoding="utf8") as f:
        f.write(payload)


if __name__ == "__main__":
    main()
