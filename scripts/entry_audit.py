"""Reconcile the frozen entry pipeline's decision flow and component predictions."""

import argparse
import json
from collections import Counter
from datetime import UTC
from pathlib import Path
from statistics import mean

from scripts.entry_forecast import OVERRUN, SCHEMA
from scripts.india_protection import CAP_PAISE


def key(row):
    return row["day"], row["symbol"], row["minute"]


def verify_decisions(result, folder):
    from scripts.entry_forecast import Predictor, decision, features
    from scripts.execution_learning import FX_STRICT, Event

    venue = result["venue"]
    model = Predictor(folder, venue, result["manifest_digest"])
    decisions = result["decisions"]
    policy = FX_STRICT if venue == "FX" else None
    rows = [Event(*key(r), tuple(r["features"]), True, None, quote_policy=policy) for r in decisions]
    if venue != "FX":
        from scripts.entry_coverage import verify_cash_coverage

        verify_cash_coverage(result, model.meta)
    expected = model.predict(venue, rows)
    for row, f in zip(decisions, expected, strict=True):
        values = row["features"]
        if venue == "FX":
            from scripts.entry_fx_audit import verify_setup
            from scripts.fx_entry_pipeline import regime
            from scripts.fx_retest_learning import PAIRS

            d, s, m = key(row)
            if (
                s not in PAIRS
                or type(m) is not int
                or m != values[1]
                or not 180 <= m < 1240
                or result["coverage"].get(s + "/" + d) != "events"
            ):
                raise ValueError("Unknown FX choice")
            verify_setup(row)
            state = regime(values)
            if state != row["state"]:
                raise ValueError("Changed FX context")
            allowed = state == "trend"
            fields = vars(f)
        else:
            from scripts.india_entry_pipeline import structure

            if values[0] != row["minute"]:
                raise ValueError("Mismatched decision time")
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
        or any(type(v) is not int or v <= 0 for v in blocked.values())
        or set(blocked) - {"NO_PRINT", "CAP", "UNRESOLVED"}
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


def verify_fx_book(coverage, book, trades, delay, signals):
    from datetime import datetime

    from scripts.fx_retest_learning import PAIRS
    from scripts.fx_score_audit import ROUND_TRIP_CENTS, SLIP_PER_SIDE

    if (
        not len(trades) <= book["attempts"] <= signals
        or book["overrun"] != sum(t["net"] < OVERRUN for t in trades)
        or book["jump_exits"] != sum(t["exit_jump"] <= -25 for t in trades)
    ):
        raise ValueError("Changed FX risk counts")
    locks = {}
    for t in trades:
        d, s, m = key(t)
        opened = t["opened"]
        midnight = int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) * 1000
        start = midnight + m * 60000
        count, free, won = locks.get((d, s), (0, 0, False))
        if (
            s not in PAIRS
            or coverage.get(s + "/" + d) != "events"
            or not 180 <= m < 1240
            or t["delay_ms"] != delay
            or t["exit"] != t["closed"]
            or not start + 100 + delay <= opened < start + 70000
            or not opened < t["closed"] < midnight + 1245 * 60000
            or count >= 3
            or opened < free + 100 + delay
            or won
            or t["gap_ms"] < 0
            or t["fees"] != ROUND_TRIP_CENTS
            or t["slip"] != 2 * SLIP_PER_SIDE
        ):
            raise ValueError("Invalid FX execution")
        locks[d, s] = (count + 1, t["closed"] + 60000, t["net"] > 0)


def verify_cash_scenario(book, trades, slip, executions):
    from scripts.india_cost_study import friction

    if book["after_slip"] != book["gross"] - book["slip"]:
        raise ValueError("Changed after-slip total")
    pending = book["unresolved"]
    if pending and (
        pending["raw_buy"] <= 0 or pending["buy"] != pending["raw_buy"] + friction(pending["raw_buy"], slip)
    ):
        raise ValueError("Wrong pending entry price")
    for t in trades + ([pending] if pending else []):
        raw = (t["raw_buy"], t.get("raw_sell"), t.get("exit"), t is pending)
        if executions.setdefault(key(t), raw) != raw:
            raise ValueError("Changed cash tape execution")
    for t in trades:
        price, exit_price = t["raw_buy"], t["raw_sell"]
        if (
            min(price, exit_price) <= 0
            or t["buy"] != price + friction(price, slip)
            or t["sell"] != exit_price - friction(exit_price, slip)
            or t["gross"] != exit_price - price
            or t["exit"] >= 360
        ):
            raise ValueError("Wrong cash execution scenario")


def check_summary(days, book, trades, reference):
    from scripts.gross_comparison import paired
    from scripts.india_cost_study import metrics

    if book.get("complete", True):
        expected = paired(days, trades, reference)
    else:
        expected = metrics(trades)
        expected["after_slip"] = expected.pop("gross")
    if "complete" in book:
        expected.update(closed=len(trades))
        extra = {"peak", "losses", "blocked", "unresolved", "after_slip", "slip", "gross", "complete"}
    else:
        extra = {"attempts", "overrun", "jump_exits"}
    if set(book) != set(expected) | extra:
        raise ValueError("Unexpected summary fields")
    if any(book.get(k) != value or k not in book for k, value in expected.items()):
        raise ValueError("Changed book summary")


def cash_choices(result):
    from scripts.india_cost_study import SLOTS

    coverage = result["coverage"]
    narrow = result["narrow_choices"]
    if len(narrow) != result["signals"].get("narrow", 0):
        raise ValueError("Changed control choices")
    for records, names in [(result["decisions"], coverage["symbols"]), (narrow, coverage["control"])]:
        if [r["day"] for r in records] != sorted({r["day"] for r in records}):
            raise ValueError("Multiple or unordered cash decisions")
        for r in records:
            if r["symbol"] not in names or r["day"] not in coverage["peer_slots"] or r["minute"] not in SLOTS:
                raise ValueError("Unknown cash choice")
    return {key(r) for r in narrow}


def audit(result, folder):
    import re

    if (
        not re.fullmatch("[0-9a-f]{64}", result["inputs"])
        or result["stage"] != "evaluate"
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
        set(result["signals"]) - arms
        or any(type(n) is not int or n < 0 for n in result["signals"].values())
        or len(index) != len(decisions)
        or reasons != Counter(result["reasons"])
        or set(reasons) - {"nonpositive", "structure", "percentile", "tail", "selected"}
        or result["signals"].get("reference", 0) != len(index)
        or result["signals"].get("filtered", 0) != len(index) - reasons["structure"]
        or result["signals"].get("model", 0) != reasons["selected"]
    ):
        raise ValueError("Unreconciled decisions")
    coverage = result["coverage"]
    if fx:
        from scripts.entry_fx_audit import verify_replay

        if result["execution"] != "strict reservation and fill":
            raise ValueError("Wrong execution policy")
        days = sorted({name.split("/")[1] for name, status in coverage.items() if status in ("events", "empty")})
        if Counter(r["state"] for r in decisions) != Counter(result["regimes"]):
            raise ValueError("Changed regime totals")
    else:
        days = sorted(coverage["peer_slots"])
        control = cash_choices(result)
    if set(result["books"]) != set(delays) or set(result["trades"]) != set(delays):
        raise ValueError("Wrong scenarios")
    executions = {}
    observations = []
    incomplete = []
    for delay in delays:
        books = result["books"][delay]
        ledgers = result["trades"][delay]
        if set(books) != arms or set(ledgers) != arms:
            raise ValueError("Missing book")
        shared = {}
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
            if fx:
                verify_replay(result, int(delay), arm, b, ts)
                verify_fx_book(coverage, b, ts, int(delay), result["signals"].get(arm, 0))
            else:
                verify_cash_scenario(b, ts, int(delay), executions)
                if arm == "narrow" and any(
                    key(t) not in control for t in ts + ([b["unresolved"]] if b["unresolved"] else [])
                ):
                    raise ValueError("Unselected control trade")
                cash_checks(result["venue"], b, ts, result["signals"].get(arm, 0))
                if b["unresolved"] and arm != "narrow":
                    admission(arm, b["unresolved"], index)
                if b["complete"] != (not (b["unresolved"] or books["reference"]["unresolved"])):
                    raise ValueError("Inconsistent completion")
            check_summary(days, b, ts, ledgers["reference"])
            seen = set()
            for t in ts:
                if t["gross"] - t["slip"] - t["fees"] - t.get("spread", 0) != t["net"]:
                    raise ValueError("Inconsistent execution costs")
                if not fx:
                    if t["day"] in seen or t["commitment"] > CAP_PAISE or t["exit"] < t["minute"] + 16:
                        raise ValueError("Invalid cash execution")
                    seen.add(t["day"])
                execution = {k: v for k, v in t.items() if k != "commitment"}
                if shared.setdefault(key(t), execution) != execution:
                    raise ValueError("Changed shared execution")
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
