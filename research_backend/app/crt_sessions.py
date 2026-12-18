"""W13 and W14 historical session experiments, on New York wall time."""
from dataclasses import asdict
from datetime import datetime, timedelta

from .crt_entries import formations
from .midnight_market import NY, Bar, stamp
from .three_candle_crt import confirmation, execute

VERSION = "MYTREADE_SESSIONS_1"
CLOCKS = {"Asia": (20, 0), "London": (2, 5), "NY AM": (7, 11),
          "SB London": (3, 4), "SB AM": (10, 11), "SB PM": (14, 15)}


def bounds(day, name):
    """Day is the FX close date. Asia opens on the preceding civil date."""
    a, b = CLOCKS[name]
    return stamp(day-timedelta(days=int(a > b)), a), stamp(day, b)


def window_at(seconds, silver=False):
    hour = datetime.fromtimestamp(seconds, NY).hour
    for name, (a, b) in CLOCKS.items():
        if name.startswith("SB ") == silver and a <= hour < (b or 24):
            return name
    return None


def freeze(minutes, start, end):
    bars = [minutes.get(t) for t in range(start, end, 60)]
    if not bars or None in bars:
        return None
    return Bar(start, bars[0].o, max(b.h for b in bars), min(b.l for b in bars),
               bars[-1].c, sum(b.v for b in bars))


def sweep(b, ref):
    low, high = b.l < ref.l, b.h > ref.h
    if low == high or not ref.l < b.c < ref.h:
        return 0
    return 1 if low else -1


def session_trade(minutes, daily, day, name, mode, variant):
    """First unambiguous M1 sweep, later shift and fresh gap. One attempt per window."""
    start, end = bounds(day, name)
    outcome = dict(session=str(day), start=start, end=end, clock=name, model=variant)
    asia = variant == "Asia sweep"
    illustrated = variant == "H1 high"
    earliest = start-900 if variant == "Early sweep" else start
    ref = freeze(minutes, *bounds(day, "Asia")) if asia else None
    if illustrated:
        ref = freeze(minutes, start-3600, start)
    if asia and ref is None:
        return dict(outcome, status="missing_reference")
    history = [minutes.get(t) for t in range(earliest-3600, earliest, 60)]
    if None in history:
        return dict(outcome, status="data_gap")
    side = 0
    for t in range(earliest, end-60, 60):
        bar = minutes.get(t)
        if bar is None:
            return dict(outcome, status="data_gap")
        now = t+60
        if not side:
            if not asia and not illustrated:
                ref = freeze(minutes, t-900, t)
            direction = sweep(bar, ref)
            history.append(bar)
            if not direction or (illustrated and direction != -1):
                continue
            side = direction
            outcome.update(direction="long" if side == 1 else "short", sweep=t,
                           reference=ref.record(), stop=bar.l-1 if side == 1 else bar.h+1,
                           target=ref.h if side == 1 else ref.l)
            continue
        if ((bar.l <= outcome["stop"] if side == 1 else bar.h >= outcome["stop"])
                or (not illustrated and (bar.h >= outcome["target"] if side == 1 else bar.l <= outcome["target"]))):
            return dict(outcome, status="level_passed")
        if "confirmed" not in outcome and now >= start and confirmation(history[-64:], bar, side, mode):
            outcome["confirmed"] = now
        history.append(bar)
        if "confirmed" not in outcome:
            continue
        zone = next(formations(history[-3:], 60, {}), None)
        if not zone or zone.side != side or zone.impulse <= outcome["sweep"] or side*(bar.c-zone.entry) <= 0:
            continue
        outcome.update(zone=asdict(zone), armed=now, entry=zone.entry)
        if illustrated:
            outcome["target"] = zone.entry + 3*(zone.entry-outcome["stop"])
        # Do not read past the first missing minute. Known exits before it survive.
        cutoff = next((u for u in range(now, end, 60) if u not in minutes), None)
        until = cutoff or end
        right = daily[:, 0].searchsorted(until*1000)
        if cutoff is None:
            # The first executable quote at the window close is the time exit.
            if right < len(daily) and daily[right, 0] < (end+60)*1000:
                right += 1
        return execute(outcome, daily[:right], end*1000, cutoff*1000 if cutoff else None)
    return dict(outcome, status="no_sweep" if not side else
                "no_zone" if "confirmed" in outcome else "no_confirmation")


def studies(minutes, daily, day):
    for name in CLOCKS:
        if name == "Asia":
            continue
        models = ("Strict", "Early sweep", "H1 high") if name.startswith("SB ") else ("Asia sweep",)
        for variant in models:
            for mode in (("MSS",) if variant == "H1 high" else ("MSS", "CISD")):
                yield name, variant, mode, session_trade(minutes, daily, day, name, mode, variant)
