"""W15 and W16 comparisons on the same CRT windows as Phases 1–3."""
from collections import deque
from datetime import datetime, timedelta

from .crt_confluence import FIELDS, summary
from .crt_sessions import bounds, window_at
from .midnight_market import NY
from .three_candle_crt import EXIT_LEAD, execute

VERSION = "MYTREADE_RANGES_1"
HORIZONS = (20, 40, 60)
WARMUP = 100


def reference(days, raid, horizon):
    """Pin prior complete FX weekdays. Never skip a missing weekday or use the raid day."""
    prior = [(t, b) for t, b in days if t+86400 <= raid][-horizon:]
    if len(prior) != horizon or any(b is None for _, b in prior):
        return None
    high = max((b for _, b in prior), key=lambda b: b.h)
    low = min((b for _, b in prior), key=lambda b: b.l)
    return dict(days=horizon, first=prior[0][0], last=prior[-1][0],
                high=high.h, high_time=high.t, low=low.l, low_time=low.t)


def reclaim(base, ref):
    raid = base["raid"]
    return (raid["l"] < ref["low"] < raid["c"] if base["direction"] == "long"
            else raid["h"] > ref["high"] > raid["c"])


def retrace(origin, extreme):
    # Round to a tradable integer point, half up, in either direction.
    return (62*origin + 38*extreme + 50)//100


def rejected(case, status):
    return dict({k: case[k] for k in FIELDS}, status=status,
                intermediate=case.get("intermediate") or case.get("confirmed"))


def fib(base, bars, step, quotes, duration, gap):
    if "confirmed" not in base:
        return base
    up = base["direction"] == "long"
    known = [b for b in bars if b.t+step <= base["confirmed"]]
    end = max(known, key=lambda b:b.h) if up else min(known, key=lambda b:b.l)
    origin = base["raid"]["l" if up else "h"]
    extreme = end.h if up else end.l
    entry = retrace(origin, extreme)
    evidence = dict(origin=origin, extreme=extreme, extreme_time=end.t, ratio=0.62)
    if (known[-1].c-entry)*(1 if up else -1) <= 0:
        return dict(rejected(base, "retracement_passed"), anchors=evidence)
    keys = (*FIELDS, "confirmed", "level_time")
    order = dict({k:base[k] for k in keys}, anchors=evidence, entry=entry, armed=base["confirmed"])
    return execute(order, quotes, (base["start"]+duration-EXIT_LEAD)*1000, gap)


def in_half(case):
    mid2 = case["first"]["h"]+case["first"]["l"]
    return 2*case["entry"] <= mid2 if case["direction"] == "long" else 2*case["entry"] >= mid2


def timed(case, quotes, duration, gap, silver=False):
    if "armed" not in case:
        return case
    name = window_at(case["armed"], silver)
    if not name:
        return rejected(case, "outside_session")
    day = datetime.fromtimestamp(case["armed"], NY).date()
    if name == "Asia":
        day += timedelta(days=1)
    close = bounds(day, name)[1]
    keys = (*FIELDS, "confirmed", "armed", "entry", "level_time", "confirmation_price",
            "zone", "intermediate", "smt")
    order = dict({k:case[k] for k in keys if k in case}, clock=name, window_end=close)
    return execute(order, quotes, (order["start"]+duration-EXIT_LEAD)*1000, gap,
                   entry_end=close*1000)


class Comparisons:
    def __init__(self):
        self.days = deque(maxlen=max(HORIZONS)+2)
        self.rows = {"MSS": {}, "CISD": {}}

    def add(self, mode, base, fvg, study, child, bars, step, quotes, duration, gap):
        target = self.rows[mode]

        def append(name, case):
            target.setdefault(name, []).append(case)

        append("Session FVG", timed(fvg, quotes, duration, gap))
        append("Silver Bullet hours", timed(fvg, quotes, duration, gap, True))
        append("62% retracement", fib(base, bars, step, quotes, duration, gap))
        half = fvg if "entry" not in fvg or in_half(fvg) else rejected(fvg,"wrong_half")
        append("Premium / discount", half)
        for horizon in HORIZONS:
            ref = reference(self.days, base["raid"]["t"], horizon)
            if ref is None:
                case = rejected(fvg, "missing_reference")
            elif not reclaim(base, ref):
                case = rejected(fvg, "no_old_sweep")
            else:
                case = fvg
            append(f"IPDA {horizon}", dict(case, ipda=ref))
        if "BOTH" in study:
            combined = study["BOTH"]["FVG"]
            if "armed" in combined:
                combined = timed(combined, child[2], duration, child[4])
            append("SMT + child + session", combined)
            if "entry" in combined and not in_half(combined):
                combined = rejected(combined, "wrong_half")
            append("All phases", combined)

    def result(self, baseline, entries):
        return {mode: {name: dict(cases=cases, summary=summary(
                    cases, baseline[mode], baseline[mode] if name=="62% retracement" else entries[mode]["FVG"]))
                for name,cases in rows.items()} for mode,rows in self.rows.items()}
