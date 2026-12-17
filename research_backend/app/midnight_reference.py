"""Midnight V6. Pattern recognition consumes only completed broker bars.

A pattern can exist even when risk admission fails. Only a final qualified
event enters the common quote simulator. No manual annotations are inputs.
"""
from hashlib import sha256
from statistics import median

from .midnight_detector import gap, quote_at, trace
from .midnight_external import external_targets
from .midnight_market import aggregate, stamp
from .midnight_normalized import check_volume
from .midnight_policy import calendar_gate, impulse, plan


def structure(bars, side, count):
    """First close through the last counter candle on the gap impulse or confirmation."""
    short = side == "short"
    middle, last = bars[-2:]
    if not (middle.c < middle.o if short else middle.c > middle.o):
        return
    recent = bars[-count-2:-2]
    counter = next((b for b in reversed(recent) if (b.c > b.o if short else b.c < b.o)), None)
    if counter is None:
        return
    pivot = counter.l if short else counter.h
    def broke(b):
        return b.c < pivot if short else b.c > pivot
    if any(broke(b) for b in recent if b.t > counter.t):
        return
    broken = middle if broke(middle) else last if broke(last) else None
    if broken is None:
        return
    # The wick must exist before the break. Equal lows/highs do not reset the anchor.
    anchor = max(recent, key=lambda b: b.h if short else -b.l)
    if anchor.t < counter.t:
        return
    extreme = anchor.h if short else anchor.l
    before = [b for b in bars[-2*count-2:-2] if b.t < anchor.t][-count:]
    level = max(b.h for b in before) if short else min(b.l for b in before)
    reclaimed = extreme > level > last.c if short else extreme < level < last.c
    if not reclaimed:
        return
    swing = dict(price=pivot, t=counter.t, known=counter.t+180)
    return swing, broken, anchor, extreme, level


def context(zones, bars, side, anchor, opening, asian, cfg):
    """Directional rejection or a sweep of the opposite range after that rejection."""
    short = side == "short"
    last = bars[-1]
    for z in reversed(zones):
        # Freeze eligibility at the sweep open. A sweep may overshoot the zone,
        # but an earlier completed quarter through its far edge retires it.
        if z["known"] > anchor.t or z.get("retired", last.t+180) <= anchor.t:
            continue
        bearish = z["side"] == "short"
        if (z["lo"] > opening if bearish else z["hi"] < opening):
            continue
        if not (last.c < opening if bearish else last.c > opening):
            continue
        direct = bearish == short
        if direct:
            if last.t+180-anchor.t > cfg["context_seconds"]:
                continue
            if not (last.c < z["lo"] if short else last.c > z["hi"]):
                continue
            if anchor.h >= z["lo"] and anchor.l <= z["hi"]:
                return dict(z, at=anchor.t+180, pattern="retest")
        else:
            if not (anchor.h > asian["asian_high"] if short else anchor.l < asian["asian_low"]):
                continue
            if not (last.c > z["hi"] if short else last.c < z["lo"]):
                continue
            # A closed rejection must precede the new extreme, never inferred from a future touch.
            touched = False
            for b in bars:
                if b.t < z["known"]:
                    continue
                if b.t >= anchor.t:
                    break
                touched |= b.h >= z["lo"] and b.l <= z["hi"]
                if touched and (b.c < z["lo"] if bearish else b.c > z["hi"]):
                    return dict(z, at=b.t+180, pattern="range_reversal")


def admit(case, bars, minutes, quotes, previous, cfg, rules, calendar, day, broken):
    side = case["branch"]
    short = side == "short"
    symbol, arm, when = case["symbol"], case["arm"], case["decision"]
    gates = case["gates"] = {}
    checkpoints = sorted({case["zone"]["at"], arm-180, arm, broken.t+180, when})
    case["scan_quote"] = quote_at(quotes, arm-180)
    case["decision_quote"] = quote = quote_at(quotes, when)
    case["checkpoints"] = []
    for t in checkpoints:
        cal = calendar_gate(calendar, [symbol[:3], symbol[3:]], t, cfg["news_exclusion_minutes"])
        ref = quote_at(quotes, t)
        if cal != "PASS":
            gates.setdefault("calendar", cal)
            case.setdefault("calendar_check", t)
        stale = not ref or ref["age_ms"] > cfg["quote_max_age_ms"]
        wide = bool(ref and not 0 <= ref["spread"] <= cfg["spread_max_points"])
        case["checkpoints"].append(dict(at=t, calendar=cal, quote=ref, stale=stale, wide=wide))
        if stale or wide:
            gates["spread"] = "STALE_OR_WIDE_QUOTE"
    # H1 direction is frozen at the start of the sweep, even across an hour boundary.
    hour = (arm-180)//3600*3600
    h1, h2 = (aggregate(minutes, hour-i*3600, 3600) for i in (2, 1))
    bias = None if not h1 or not h2 or h1.c == h2.c else "short" if h1.c > h2.c else "long"
    case["bias_bars"] = [h.record() for h in (h1,h2) if h]
    case["hypothesis"]["bias"] = bias
    gates.update(calendar=gates.get("calendar","PASS"), spread=gates.get("spread","PASS"),
                 bias="PASS" if bias == side else "MISSING_OR_CONFLICTING_BIAS",
                 reaction="PASS", sweep="PASS")
    breached = any((b.h > case["extreme"] if short else b.l < case["extreme"])
                   for b in bars if b.t >= arm)
    gates["invalidation"] = "ARM_EXTREME_BREACHED" if breached else "PASS"
    history = [b for b in bars if b.t < broken.t][-rules["volume_lookback"]:]
    med = median(b.v for b in history) if len(history) == rules["volume_lookback"] else None
    volume = case["volume"] = dict(value=broken.v, median=med, from_t=history[0].t,
                                   passed=med is not None and broken.v > med)
    gates["volume"] = check_volume(volume, minutes, broken.t, cfg) or "PASS"
    case["impulse"] = impulse(broken, history, cfg)
    gates["displacement"] = "PASS" if case["impulse"]["passed"] else "NO_DISPLACEMENT"
    edge = case["entry_gap"]["lo" if short else "hi"]
    levels, case["external_levels"] = external_targets(day, minutes, previous, when, side, edge, quote)
    proposed, reason = plan(side, edge, case["extreme"], levels, cfg, quote["spread"] if quote else 0)
    # Rejected proposals are displayed too. Preserve the original rejection
    # and external price but never present an uncapped V6 target.
    if proposed.get("planned_R", 0) > cfg["target_cap_R"]:
        proposed.update(external_target=proposed["target"], external_source=proposed["target_source"],
                        target=edge+(-1 if short else 1)*cfg["target_cap_R"]*proposed["risk"],
                        planned_R=cfg["target_cap_R"], target_source="capped_external")
    case["plan"] = proposed
    gates["plan"] = reason
    return next((gates[k] for k in ("calendar","spread","bias","invalidation","volume","displacement","plan")
                 if gates[k] != "PASS"), None)


def detect_reference(symbol, day, minutes, quotes, previous, cfg, rules, cutoff, calendar, *, match_structure=structure, initial_zones=()):
    start, scan, close = (stamp(day,h) for h in (0,rules["open_hour"],rules["end_hour"]))
    bars, quarters, zones, result = [], [], [dict(z) for z in initial_zones], []
    used = set()
    missed = None
    for t in range(start, min(cutoff,close)-179, 180):
        b = aggregate(minutes,t,180)
        if b is None:
            missed = t
            break
        bars.append(b)
        when = t+180
        if t == scan:
            asian = dict(asian_high=max(x.h for x in bars[:-1]), asian_low=min(x.l for x in bars[:-1]))
        if when % 900 == 0:
            quarters.append(aggregate(minutes,when-900,900))
            for z in zones:
                if (b.c > z["hi"] if z["side"]=="short" else b.c < z["lo"]):
                    z.setdefault("retired", when)
            if len(quarters) >= 3:
                z = gap(*quarters[-3:],900)
                if z:
                    zones.append(z)
        if t < scan or when >= close:
            continue
        formed = gap(*bars[-3:],180)
        if not formed:
            continue
        side = formed["side"]
        match = match_structure(bars, side, cfg["structure_bars"])
        if not match:
            continue
        swing, broken, anchor, extreme, level = match
        if anchor.t < scan or (side,anchor.t) in used:
            continue
        zone = context(zones, bars, side, anchor, bars[0].o, asian, cfg)
        if not zone:
            continue
        used.add((side,anchor.t))
        arm = anchor.t+180
        raw = f"{rules['rule_version']}/{symbol}/{day}/reference/{side}/{arm}"
        case = dict(id=sha256(raw.encode()).hexdigest()[:20], symbol=symbol, day=str(day),
                    variant="reference", branch=side, arm=arm, swing=swing, extreme=extreme,
                    midnight=bars[0].o, context=asian, zone=zone, reaction=zone, decision=when,
                    pattern=zone["pattern"], entry_gap=formed, events=[],
                    hypothesis=dict(at=anchor.t, side=side, level="local_high" if side=="short" else "local_low",
                                    price=level, stand_aside="Any wick beyond the structural extreme"),
                    sweep=dict(at=arm, extreme=extreme, reclaimed=True, confirmed=when),
                    mss=dict(at=broken.t+180, bar=broken.record(), broken=swing["price"]),
                    trigger_ids=[f"MSS-{broken.t}", f"FVG-{t-360}-{t}"])
        reason = admit(case, bars, minutes, quotes, previous, cfg, rules, calendar, day, broken)
        trace(case, zone["at"], "context")
        trace(case, arm, "swept")
        trace(case, arm, "armed")
        trace(case, broken.t+180, "mss")
        trace(case, when, "pattern")
        trace(case, when, "rejected" if reason else "qualified", reason)
        result.append(case)
    return result, dict(midnight=bars[0].o if bars else None, first_missing=missed, bars_3m=len(bars),
                        bars_15m=len(quarters), zones=zones, m1=minutes.evidence)
