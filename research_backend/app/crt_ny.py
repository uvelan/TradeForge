"""New York reversal. Freeze one setup before comparing retest timing."""
from dataclasses import asdict

import numpy as np

from .crt_entries import formations
from .crt_phase7 import HOUR, STEP, PRE_NY_HOURS, aggregate, breached, extreme, h4_reclaim, divergence
from .crt_sessions import bounds, sweep
from .three_candle_crt import EXIT_LEAD, execute, pivot

VERSION = "NY_REVERSAL_2"
MODES = ("intrabar", "close")
LOOKBACK = 6


def hourly_smt(primary, peer, side):
    """Nearest aligned pair of prior extremes, using completed H1 bars only."""
    def anchor(bars):
        return min(reversed(bars), key=lambda x: side * extreme(x, side))

    for width in range(2, LOOKBACK+1):
        left = anchor(primary[-width-1:-1])
        right = anchor(peer[-width-1:-1])
        if abs(left.t-right.t) > HOUR:
            continue
        a, b = extreme(left, side), extreme(right, side)
        c, d = extreme(primary[-1], side), extreme(peer[-1], side)
        if (c-a)*(d-b) < 0:
            return dict(event=dict(confirmed_at=primary[-1].t+HOUR, hours=width,
                                   primary=[a, c], peer=[b, d], primary_time=left.t,
                                   peer_time=right.t, leader="primary" if side*(c-a)<0 else "peer"))
    return None


def trigger_level(hours, bars, idx, side):
    """Choose one structure level for both clocks, before observing the retest."""
    if pivot(hours, len(hours)-2, -side, 1):
        level = extreme(hours[-2], -side)
        source = next(b for b in reversed(bars) if b.t < hours[-1].t and extreme(b, -side)==level)
        return "MSS", level, source.t
    # Use the latest intact lower high (higher low for shorts) before the raid low/high.
    swings = [i for i in range(1, idx) if pivot(bars, i, -side, 1)]
    if len(swings) >= 2:
        older, recent = swings[-2:]
        level = extreme(bars[recent], -side)
        if (side*(level-extreme(bars[older], -side)) < 0 and
                all(side*(b.c-level) <= 0 for b in bars[recent+1:idx+1])):
            return "MSS", level, bars[recent].t
    # CISD uses the open of the final opposing run into the sweep.
    i = idx
    if side*(bars[i].c-bars[i].o) >= 0:
        i -= 1
    if i < 0 or side*(bars[i].c-bars[i].o) >= 0:
        return None
    while i and side*(bars[i-1].c-bars[i-1].o) < 0:
        i -= 1
    if i:
        return "CISD", bars[i].o, bars[i].t
    return None


def retest(bars, idx, side, level, stop):
    for i in range(len(bars)-1, idx+1, -1):
        zone = next(formations(bars[i-2:i+1], STEP, {}), None)
        if (zone and zone.side == side and side*(zone.entry-stop)>0
                and side*(level-zone.entry)>=0 and not any(zone.touched(x) for x in bars[i+1:])):
            return zone.entry, asdict(zone)
    return level, None


def compare_clocks(case, side, five, quotes, gap, end, deadline):
    """An intrabar decision uses only a bid tick. A close uses only completed bars."""
    start = case["intermediate"]
    level = case["break_level"]
    ticks = quotes[quotes[:, 0].searchsorted(start*1000):]
    pending = ticks[:ticks[:, 0].searchsorted(end*1000)]
    if side*(case["raid"]["c"]-level)>0:
        # A break already confirmed by the H1 close is common to both arms.
        times = dict.fromkeys(MODES, start*1000)
    else:
        hits = np.flatnonzero(side*(pending[:, 1]-level)>0)
        times = dict(intrabar=int(pending[hits[0], 0]) if len(hits) else None,
                     close=next(((b.t+STEP)*1000 for b in five if start<=b.t and b.t+STEP<end
                                 and side*(b.c-level)>0), None))
    passed = np.flatnonzero((side*(pending[:,1]-case["stop"])<=0) |
                            (side*(pending[:,1]-case["target"])>=0))
    results = {}
    for mode, ms in times.items():
        # No order can fill within the decision millisecond. A stop or target
        # reached by then invalidates either entry, even at an exact bar boundary.
        if len(passed) and (ms is None or pending[passed[0], 0] <= ms):
            results[mode] = dict(case, status="level_passed")
        elif ms is None:
            interrupted = gap is not None and gap < end*1000
            results[mode] = dict(case, status="data_gap" if interrupted else "no_break")
        else:
            order = dict(case, confirmed=ms//1000, armed=ms//1000, armed_ms=ms)
            # Exclude *all* ticks with the decision timestamp, including duplicate milliseconds.
            later = ticks[ticks[:,0].searchsorted(ms, side="right"):]
            results[mode] = execute(order, later, deadline, gap, entry_end=end*1000)
    return results


def attempt(day, previous, hours, paired_hours, five, quotes, gap, settings):
    opening, end = bounds(day, "NY AM")
    base = dict(session=str(day), start=opening, clock="NY AM")

    def skip(reason):
        return {mode:dict(base, status=reason) for mode in MODES}

    if settings.require_daily and previous is None:
        return skip("missing_previous_day")
    reason = "no_hourly_reclaim"
    # 06:00 through 09:00 H1 starts. The final decision must precede 11:00.
    for offset in range(settings.first_hour-6, (end-opening)//HOUR):
        n = PRE_NY_HOURS+offset
        known = opening+offset*HOUR
        if (min(len(hours),len(paired_hours)) < n or not five or five[-1].t+STEP < known):
            return skip("data_gap")
        ref, raid = hours[n-2:n]
        side = sweep(raid, ref)
        if not side:
            continue
        h4 = h4_reclaim(hours[:n], side)
        daily = breached(aggregate(hours[:n]), previous, side) if previous else None
        if not h4 or (settings.require_daily and not daily):
            reason = "no_htf_sweep"
            continue
        if settings.smt_reference == "session":
            pre = PRE_NY_HOURS
            proof = divergence(aggregate(hours[:pre]), aggregate(paired_hours[:pre]),
                               hours[pre:n], paired_hours[pre:n], side)
            smt = dict(event=dict(confirmed_at=known, **proof)) if proof else None
        else:
            smt = hourly_smt(hours[:n], paired_hours[:n], side)
        if not smt:
            reason = "no_smt"
            continue
        bars = [b for b in five if ref.t <= b.t < known]
        edge = extreme(raid, side)
        idx = max(i for i,b in enumerate(bars) if b.t>=raid.t and extreme(b,side)==edge)
        signal = trigger_level(hours[:n], bars, idx, side)
        if not signal:
            reason = "no_structure_level"
            continue
        kind, level, source = signal
        stop = edge-side
        entry, zone = (retest(bars, idx, side, level, stop)
                       if settings.use_fvg else (level, None))
        target = entry+2*(entry-stop)
        if side*(entry-stop)<=0 or side*(target-level)<=0 or side*(target-raid.c)<=0:
            reason = "invalid_geometry"
            continue
        case = dict(base, direction="long" if side==1 else "short", h4=h4, daily_sweep=daily,
                    reference=ref.record(), raid=raid.record(), intermediate=known,
                    sweep=bars[idx].t, smt=smt, trigger=kind, level_time=source,
                    break_level=level, entry=entry, zone=zone or {}, stop=stop, target=target)
        deadline = (hours[0].t+86400-EXIT_LEAD)*1000
        return compare_clocks(case, side, five, quotes, gap, end, deadline)
    return skip(reason)
