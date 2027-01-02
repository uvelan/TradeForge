"""Strict historical FX simulation with pre-decision regimes and realized jump attribution."""

from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import numpy as np

from scripts import entry_forecast as forecast
from scripts import fx_retest_learning as fx
from scripts.fx_archive_study import sessions
from scripts.fx_gross_study import attribution, choices
from scripts.gross_comparison import paired


def context(t, b, a, at):
    """Use only the first decision tick, even when timestamps repeat."""
    j = int(t.searchsorted(at))
    if j >= len(t) or t[j] != at:
        raise ValueError("No decision quote")
    i = int(t.searchsorted(at - 300000))
    width = a[i : j + 1] - b[i : j + 1]
    jump = max(np.abs(np.diff(x[i : j + 1])).max(initial=0) for x in (a, b))
    return int(jump), int(width.max())


def regime(features):
    x = dict(zip(forecast.features("FX"), features, strict=True))
    if x["prior_jump"] >= 25 or x["prior_widest"] > 10:
        return "shock"
    if x["move30"] <= 0:
        return "countertrend"
    if x["path_efficiency"] < 0.1:
        return "range"
    return "trend"


def observe(symbol, day, tape, delay):
    if type(delay) is not int or delay not in (250, 500, 1000):
        raise ValueError("Invalid execution delay")
    t, b, a = tape
    costs = {}

    def capture(minute, side, n, z):
        if minute in costs:
            raise ValueError("Duplicate execution")
        quote = b if side == 1 else a
        costs[minute] = dict(
            **attribution(b, a, side, n, z),
            opened=int(t[n]),
            closed=int(t[z]),
            delay_ms=delay,
            exit_jump=int(side * (quote[z] - quote[z - 1])),
            gap_ms=int(t[z] - t[z - 1]),
        )

    rows = fx.events(symbol, day, t, b, a, delay, strict_cost=True, on_fill=capture)
    for r in rows:
        c = costs.get(r.minute)
        if (c is None) != (r.net is None) or (
            c
            and (
                c["gross"] - c["spread"] - c["fees"] - c["slip"] != r.net
                or c["closed"] != r.end
                or c["closed"] <= c["opened"]
                or c["opened"] < r.at + 100 + delay
            )
        ):
            raise ValueError("Changed execution")
    return rows, costs


def stream(config, coverage):
    if not config["months"] or config["months"] != sorted(set(config["months"])):
        raise ValueError("Duplicate or unsorted months")
    for period in config["months"]:
        for symbol in fx.PAIRS:
            file = f"Exness_{symbol}_Raw_Spread_{period.replace('-', '_')}.zip"
            for day, tape in sessions(Path(config["root"]) / file, symbol, period, config["receipts"][file]):
                key = symbol + "/" + day
                if key in coverage:
                    raise ValueError("Duplicate pair-day")
                if tape is None:
                    coverage[key] = "missing"
                    continue
                try:
                    rows, costs = observe(symbol, day, tape, 250)
                except ValueError as exc:
                    if str(exc) != "Incomplete FX session":
                        raise
                    coverage[key] = "incomplete"
                    continue
                coverage[key] = "events" if rows else "empty"
                extended = [replace(r, features=(*r.features, *context(*tape, r.at))) for r in rows]
                yield symbol, day, tape, rows, extended, costs


def development(config, coverage):
    for _, _, _, _, rows, costs in stream(config, coverage):
        for r in rows:
            yield r, costs.get(r.minute, {}).get("gross")


def evaluate(config, model):
    coverage = {}
    regimes = Counter()
    reasons = Counter()
    ledgers = defaultdict(lambda: defaultdict(list))
    attempts = Counter()
    signals = Counter()
    predictions = []
    dates = set()
    priced = events = 0
    for symbol, day, tape, base, extended, costs in stream(config, coverage):
        dates.add(day)
        priced += len(costs)
        events += len(base)
        masks = dict(reference=[], filtered=[], model=[])
        scenarios = {}
        forecasts = model.predict("FX", extended)
        for r, y, f in zip(base, extended, forecasts, strict=True):
            state = regime(y.features)
            good = "resume" in choices(r.features, r.quality)
            keep = good and state == "trend"
            reason = forecast.decision(model.meta, keep, f)
            masks["reference"].append(good)
            masks["filtered"].append(keep)
            masks["model"].append(reason == "selected")
            if good:
                regimes[state] += 1
                reasons[reason] += 1
                scenarios[r.minute] = {}
                predictions.append(
                    dict(
                        day=day,
                        symbol=symbol,
                        minute=r.minute,
                        at=r.at,
                        scenarios=scenarios[r.minute],
                        features=tuple(map(float, y.features)),
                        state=state,
                        reason=reason,
                        **vars(f),
                        expected=f.value,
                    )
                )
        signals.update({k: sum(v) for k, v in masks.items()})
        for delay in (250, 500, 1000):
            if delay == 250:
                rows, actual = base, costs
            else:
                rows, actual = observe(symbol, day, tape, delay)
                if [(r.minute, r.features, r.quality, r.at) for r in rows] != [
                    (r.minute, r.features, r.quality, r.at) for r in base
                ]:
                    raise ValueError("Unstable stress signals")
            # Record outcomes only after freezing all masks, including blocked opportunities.
            for r in rows:
                if r.minute in scenarios:
                    scenarios[r.minute][str(delay)] = dict(end=r.end, net=r.net)
            for arm, mask in masks.items():
                n, ts = fx.book(rows, mask)
                attempts[delay, arm] += n
                for t in ts:
                    t.update(actual[t["minute"]])
                ledgers[delay][arm].extend(ts)
    if not dates:
        raise ValueError("No covered sessions")
    summary = {}
    for delay, arms in ledgers.items():
        summary[delay] = {}
        for arm, ts in arms.items():
            summary[delay][arm] = dict(
                **paired(sorted(dates), ts, arms["reference"]),
                attempts=attempts[delay, arm],
                overrun=sum(t["net"] < forecast.OVERRUN for t in ts),
                jump_exits=sum(t["exit_jump"] <= -25 for t in ts),
            )
    return dict(
        diagnostic_only=True,
        order_authority=False,
        events=events,
        priced=priced,
        coverage=coverage,
        regimes=regimes,
        reasons=reasons,
        signals=signals,
        books=summary,
        decisions=predictions,
        trades=ledgers,
        execution="strict reservation and fill",
    )
