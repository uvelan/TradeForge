"""Offline cash entry comparisons. Never submit an order or overwrite a model."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date

import numpy as np

from scripts.india_cost_study import Book, cost, friction
from scripts.india_signal_quality import signals


@dataclass(frozen=True)
class Entry:
    kind: str
    rank: float


def candidates(venue, bars, history):
    """Look for a confirmed recovery or trend pullback using completed candles."""
    return _candidates(venue, bars, history, signals(venue, bars))


def _candidates(venue, bars, history, eligible, *, supported=None):
    if len(history) < 20:
        return {}
    volumes = np.asarray(history)
    if volumes.dtype.kind not in "iu" or volumes.shape != (20, 360) or (volumes < 0).any():
        raise ValueError("Expected 20 preceding volume sessions")
    _, o, h, l, c, v = bars.T
    vwap = (c.astype(float) * v).cumsum() / np.maximum(v.astype(float).cumsum(), 1.0)
    support = int(l[:15].min())
    out = {}
    for m, _, _ in eligible:
        current = int(c[m])
        # Compare participation with the identical minute range in earlier sessions.
        normal = volumes[:, m - 4 : m + 1]
        if (normal <= 0).any():
            continue
        if supported is not None:
            supported.add(m)
        relative = float(v[m - 4 : m + 1].sum() / np.median(normal.sum(axis=1)))
        drag = cost(venue, current, current) + 2 * friction(current, 2)
        # Demand two closing confirmations, modest upper wick and no thin prints.
        if (
            relative < 1.2
            or current <= h[m - 1]
            or c[m - 1] <= c[m - 2]
            or current <= o[m]
            or h[m] - current > current - o[m]
            or h[m] - l[m] > 4 * drag
        ):
            continue
        # A close back above the opening floor must follow a failed breakdown.
        if min(l[m - 4 : m - 1]) < support and min(c[m - 1 : m + 1]) > support and vwap[m] - current >= 1.5 * drag:
            kind = "reclaim"
            room = vwap[m] - current
        # Require an earlier upswing, then a retest and two closes back above VWAP.
        elif (
            vwap[m] > vwap[m - 15]
            and c[m - 5] > vwap[m - 5]
            and (l[m - 4 : m - 1] <= vwap[m - 4 : m - 1]).any()
            and (c[m - 1 : m + 1] > vwap[m - 1 : m + 1]).all()
            and max(h[m - 20 : m - 4]) - current >= 1.5 * drag
        ):
            kind = "pullback"
            room = max(h[m - 20 : m - 4]) - current
        else:
            continue
        out[m] = Entry(kind, float(min(5.0, room / drag) * min(relative, 3.0)))
    return out


def first(choices, kind=None):
    """Commit to the earliest eligible minute. Rank simultaneous signals only."""
    keys = [key for key, entry in choices.items() if kind is None or entry.kind == kind]
    return min(keys, key=lambda k: (k[0], -choices[k].rank, k[1]), default=None)


def study(venue, calendar, tape, start, *, symbols, slips=(2, 5)):
    """One constant-cap book per diagnostic. Prior dates warm up volume only."""
    if (
        venue not in ("NSE", "BSE")
        or not slips
        or len(set(slips)) != len(slips)
        or any(type(x) is not int or x not in (2, 5) for x in slips)
    ):
        raise ValueError("Invalid study")
    dates = set(calendar)
    names = sorted(symbols)
    if (
        list(calendar) != sorted(dates)
        or start not in dates
        or not tape
        or any(type(d) is not str or date.fromisoformat(d).isoformat() != d for d in calendar)
        or not names
        or len(names) != len(set(names))
        or any(not s for s in names)
        or any(d not in dates or s not in names for d, s in tape)
        or not any(d >= start for d, s in tape)
    ):
        raise ValueError("Invalid calendar or missing test coverage")
    history = defaultdict(lambda: deque(maxlen=20))
    arms = ("reference", "screen", "first_screen", "reclaim", "pullback", "combined")
    books = {(arm, slip): Book(venue, "timer", slip) for arm in arms for slip in slips}
    counts = dict.fromkeys(arms, 0)
    missed = missed_test = priced_test = 0
    history_slots = {}
    candidates_by_kind = dict(reclaim=0, pullback=0)
    for day in calendar:
        supported = set()
        choices = {}
        available = {}
        quality = {}
        for name in names:
            b = tape.get((day, name))
            if b is None:
                history[name].clear()
                missed += 1
                missed_test += int(day >= start)
                continue
            eligible = signals(venue, b)
            if day >= start:
                priced_test += int((b[:, 5] > 0).any())
                for m, _, good in eligible:
                    available[m, name] = (m, name, b, True)
                    if good:
                        quality[m, name] = Entry("screen", 1.0)
                entries = _candidates(venue, b, history[name], eligible, supported=supported)
                for m, entry in entries.items():
                    choices[m, name] = entry
                    candidates_by_kind[entry.kind] += 1
            history[name].append(b[:, 5].copy())
        if day < start:
            continue
        history_slots[day] = len(supported)
        for arm in arms:
            if arm == "reference":
                keys = sorted(available)
            elif arm == "screen":
                keys = sorted(quality)
            else:
                picked = first(quality) if arm == "first_screen" else first(choices, None if arm == "combined" else arm)
                keys = [] if picked is None else [picked]
            counts[arm] += len(keys)
            for slip in slips:
                books[arm, slip].session(day, [available[k] for k in keys])
    if not priced_test:
        raise ValueError("No priced test coverage")
    results = {str(s): {arm: books[arm, s].report(counts[arm]) for arm in arms} for s in slips}
    history_coverage = any(history_slots.values())
    for reports in results.values():
        for arm in ("reclaim", "pullback", "combined"):
            reports[arm]["available"] = history_coverage
    return dict(
        venue=venue,
        diagnostic_only=True,
        order_authority=False,
        priced_test=priced_test,
        history_slots=history_slots,
        history_coverage=history_coverage,
        missing=missed,
        missing_test=missed_test,
        expected=len(calendar) * len(names),
        expected_test=sum(d >= start for d in calendar) * len(names),
        signals=counts,
        candidates=candidates_by_kind,
        books=results,
    )
