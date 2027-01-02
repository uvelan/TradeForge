"""Independent India archives, same-minute peer selection and one-share simulations."""

import calendar
import gzip
import json
from collections import Counter, defaultdict, deque
from datetime import date
from hashlib import sha256
from pathlib import Path

import numpy as np

from scripts import entry_forecast as forecast
from scripts import india_signal_quality as cash
from scripts.execution_learning import Event
from scripts.gross_comparison import paired
from scripts.india_cost_study import Book, cost, exit_price, friction
from scripts.india_entry_study import _candidates, first
from scripts.india_gross_study import annotate, picks
from scripts.india_protection import CAP_PAISE
from scripts.india_train import regular_sessions


def load(config, coverage):
    venue = config["venue"]
    dates = set(config["dates"])
    names = config["symbols"]
    if (
        not names
        or len(set(names.values())) != len(names)
        or not all(names)
        or not all(names.values())
        or list(config["dates"]) != sorted(dates)
        or {d[:7] for d in dates} != set(config["months"])
        or any(date.fromisoformat(d).isoformat() != d for d in dates)
    ):
        raise ValueError("Invalid names or scheduled dates")
    tape = {}
    stats = Counter()
    unknown = []
    quarantine = []
    for period in config["months"]:
        year, month = map(int, period.split("-"))
        last = calendar.monthrange(year, month)[1]
        schedule = {date(year, month, i): f"{period}-{i:02}" in dates for i in range(1, last + 1)}
        for name, key in names.items():
            row = config["pages"][period][key]
            if row is None:
                unknown.append([period, name])
                continue
            path = Path(row["path"])
            if path.name != f"{venue}-{key}-{month}.json.gz":
                raise ValueError("Wrong instrument or venue")
            payload = path.read_bytes()
            if sha256(payload).hexdigest() != row["sha256"]:
                raise ValueError("Changed candle history")
            data = json.loads(gzip.decompress(payload))
            if data["status"] != "success" or not isinstance(data["data"]["candles"], list):
                raise ValueError("Invalid response")
            data["data"].update(symbol=name, start=period + "-01", end=f"{period}-{last}")
            for day, bars in regular_sessions(data, venue, stats, schedule, quarantine=quarantine):
                k = str(day), name
                if k in tape or str(day) not in dates:
                    raise ValueError("Duplicate or unexpected session")
                tape[k] = bars
    coverage.update(counts=stats, unavailable=unknown, quarantine=quarantine)
    return tape


def inputs(bars):
    close = bars[:, 4].astype(float)
    volume = bars[:, 5].astype(float)
    vwap = (volume * close).cumsum() / np.maximum(1, volume.cumsum())
    return close, vwap


def extend(base, m, close, vwap):
    scale = 10000 / close[m]
    return (*base, (close[m - 15] - close[m - 30]) * scale, (vwap[m - 15] - vwap[m - 30]) * scale)


def label(venue, b, m):
    if b[m + 1, 5] <= 0:
        return None, None
    entry = int(b[m + 1, 4])
    buy = entry + friction(entry, 2)
    if buy + cost(venue, buy, buy) > CAP_PAISE:
        return None, None
    outcome = exit_price(b, m, buy, False)
    if outcome is None:
        return None, None
    raw = outcome[1]
    sell = raw - friction(raw, 2)
    return raw - entry, sell - buy - cost(venue, buy, sell)


def development(config, coverage):
    venue = config["venue"]
    tape = load(config, coverage)
    coverage.update(expected=len(config["dates"]) * len(config["symbols"]), observed=len(tape))
    for (d, s), b in sorted(tape.items()):
        close, vwap = inputs(b)
        for m, x, quality in cash.signals(venue, b):
            gross, net = label(venue, b, m)
            yield Event(d, s, m, extend(x, m, close, vwap), quality, net), gross


def structure(venue, x):
    """Persistent earlier trend on NSE. Reject weak or wick-dominated BSE rebounds."""
    if venue == "NSE":
        return x["prior_trend"] > 0 and x["vwap_slope_prior"] > 0 and x["move30"] > 0
    if venue == "BSE":
        return x["wick"] <= x["body"] and x["position"] >= 0.25
    raise ValueError("Wrong venue")


def choose(venue, day, current, history, control):
    rows = {}
    candidates = {}
    snapshots = defaultdict(dict)
    for s, b in current.items():
        signals = cash.signals(venue, b)
        close, vwap = inputs(b)
        for m, x, good in signals:
            y = extend(x, m, close, vwap)
            rows[m, s] = Event(day, s, m, y, good, None)
            snapshots[m][s] = dict(zip(forecast.features(venue), y, strict=True))
        if venue == "NSE":
            for m, e in _candidates(venue, b, history[s], signals).items():
                if e.kind == "pullback":
                    candidates[m, s] = e
    if venue == "NSE":
        narrow = first({k: v for k, v in candidates.items() if k[1] in control})
        wide = first(candidates)
    else:

        def earliest(subset):
            for m in sorted(snapshots):
                group = {s: x for s, x in snapshots[m].items() if s in subset}
                name = picks(group).get("recovery")
                if name is not None:
                    return m, name
            return None

        narrow = earliest(control)
        wide = earliest(current)
    if venue == "NSE":
        valid = {s: np.all(np.asarray(history[s]) > 0, axis=0) for s in current if len(history[s]) == 20}
        groups = [{s for s in group if s in valid and valid[s][m - 4 : m + 1].all()} for m, group in snapshots.items()]
        limit = 1
    else:
        groups = [set(group) for group in snapshots.values()]
        limit = 6
    support = dict(narrow=sum(len(g & control) >= limit for g in groups), wide=sum(len(g) >= limit for g in groups))
    return narrow, wide, rows.get(wide), support


def evaluate(config, model):
    venue = config["venue"]
    coverage = {}
    tape = load(config, coverage)
    names = config["symbols"]
    control = set(config["control"])
    if not control or not control.issubset(names) or len(control) != len(config["control"]):
        raise ValueError("Invalid comparator")
    dates = config["dates"]
    start = model.meta["test"]
    days = [d for d in dates if d >= start]
    if not days or (venue == "NSE" and dates.index(days[0]) < 20):
        raise ValueError("Incomplete history")
    missing = priced = 0
    history = defaultdict(lambda: deque(maxlen=20))
    arms = ("narrow", "reference", "filtered", "model")
    books = {(slip, arm): Book(venue, "timer", slip) for arm in arms for slip in (2, 5)}
    counts = Counter()
    reasons = Counter()
    predictions = []
    peer_slots = {}
    for day in dates:
        current = {s: tape[day, s] for s in names if (day, s) in tape}
        if day >= start:
            missing += len(names) - len(current)
            priced += sum(bool((b[:, 5] > 0).any()) for b in current.values())
            old, key, row, peer_slots[day] = choose(venue, day, current, history, control)
            selected = {"narrow": old, "reference": key}
            if row is not None:
                x = dict(zip(forecast.features(venue), row.features, strict=True))
                keep = structure(venue, x)
                (f,) = model.predict(venue, [row])
                reason = forecast.decision(model.meta, keep, f)
                reasons[reason] += 1
                predictions.append(
                    dict(
                        day=day,
                        symbol=row.symbol,
                        minute=row.minute,
                        features=tuple(map(float, row.features)),
                        reason=reason,
                        gross=f.gross,
                        cost=f.cost,
                        expected=f.value,
                    )
                )
                if keep:
                    selected["filtered"] = key
                if reason == "selected":
                    selected["model"] = key
            for arm, k in selected.items():
                if k is None:
                    continue
                counts[arm] += 1
                m, s = k
                for slip in (2, 5):
                    books[slip, arm].session(day, [(m, s, current[s], True)])
        for s in names:
            if s in current:
                history[s].append(current[s][:, 5].copy())
            else:
                history[s].clear()
    supported = {k: sum(day[k] > 0 for day in peer_slots.values()) for k in ("narrow", "wide")}
    warmup = [d for d in dates if d < start]
    excluded = {(q["symbol"], q["at"][:10]) for q in coverage["quarantine"]}
    coverage.update(
        supported=supported,
        warmup_expected=len(warmup) * len(names),
        warmup_missing=sum((d, s) not in tape for d in warmup for s in names),
        warmup_quarantined=sum(d in warmup for _, d in excluded),
        test_quarantined=sum(d in days for _, d in excluded),
    )
    if not priced or not all(supported.values()):
        raise ValueError("No supported test coverage")
    coverage.update(expected=len(names) * len(days), missing=missing, priced=priced, peer_slots=peer_slots)
    result = {}
    trades = {}
    for slip in (2, 5):
        result[slip] = {}
        trades[slip] = {}
        for arm in arms:
            b = books[slip, arm].report(counts[arm])
            annotate(b, tape)
            trades[slip][arm] = b.pop("trades")
            result[slip][arm] = b
        for arm, items in trades[slip].items():
            comparable = not (result[slip][arm]["unresolved"] or result[slip]["reference"]["unresolved"])
            result[slip][arm]["complete"] = comparable
            if comparable:
                result[slip][arm].update(paired(days, items, trades[slip]["reference"]))
    return dict(
        diagnostic_only=True,
        order_authority=False,
        coverage=coverage,
        signals=counts,
        reasons=reasons,
        forecast_units="conditional paise at 2 bps on a priced fill",
        decisions=predictions,
        books=result,
        trades=trades,
    )
