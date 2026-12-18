"""New York liquidity sweep and retest. All time keys are UTC seconds until execution."""
from .crt_sessions import bounds, sweep
from .midnight_market import Bar
from .three_candle_crt import EXIT_LEAD, confirmation, execute, pivot

VERSION = "NY_CRT_SESSION_SMT_1"
HOUR = 3600
STEP = 300
PER_HOUR = HOUR // STEP
PRE_NY_HOURS = 14  # 17:00 prior day to 07:00 New York


def aggregate(bars):
    return Bar(bars[0].t, bars[0].o, max(x.h for x in bars), min(x.l for x in bars),
               bars[-1].c, sum(x.v for x in bars))


def extreme(bar, side):
    return bar.l if side == 1 else bar.h


def breached(bar, ref, side):
    return side*(extreme(bar, side)-extreme(ref, side)) < 0


def h4_reclaim(hours, side):
    """Only finished blocks since rollover. Sweeps of both edges are allowed on H4."""
    blocks = [aggregate(hours[i:i+4]) for i in range(0, len(hours)-3, 4)]
    for first, raid in reversed(list(zip(blocks, blocks[1:]))):
        if breached(raid, first, side) and first.l < raid.c < first.h:
            return dict(reference=first.record(), raid=raid.record())
    return None


def shift(history, bar, side):
    """Internal MSS uses one neighbour per side. Prefer it on a simultaneous CISD."""
    if side*(bar.c-bar.o) > 0 and 2*abs(bar.c-bar.o) >= bar.h-bar.l:
        swings = []
        for i in range(len(history)-2, 0, -1):
            if pivot(history, i, -side, 1):
                swings.append(i)
                if len(swings) == 2:
                    recent, older = swings
                    level = extreme(history[recent], -side)
                    if (side*(level-extreme(history[older], -side)) < 0
                            and side*(bar.c-level) > 0
                            and all(side*(x.c-level) <= 0 for x in history[recent+1:])):
                        return "MSS", level, history[recent].t
                    break
    signal = confirmation(history, bar, side, "CISD")
    if signal:
        return "CISD", *signal
    return None


def divergence(left, right, primary, peer, side):
    """Compare running NY extremes against each instrument's frozen pre-NY range."""
    new_left, new_right = aggregate(primary), aggregate(peer)
    a, b = extreme(left, side), extreme(right, side)
    c, d = extreme(new_left, side), extreme(new_right, side)
    if (c-a)*(d-b) < 0:
        return dict(primary=[a, c], peer=[b, d], leader="primary" if side*(c-a)<0 else "peer")
    return None


def attempt(day, previous, hours, paired_hours, five, paired_five, quotes, gap):
    """First qualified order of the day. Inputs end at the first gap on each leg."""
    opening, close = bounds(day, "NY AM")
    base = dict(session=str(day), start=opening, clock="NY AM")
    if previous is None:
        return dict(base, status="missing_previous_day")
    # Each M5 stream starts one hour before NY for swing history.
    available = min(len(five), len(paired_five))
    if min(len(hours), len(paired_hours)) <= PRE_NY_HOURS or available < 2*PER_HOUR:
        return dict(base, status="data_gap")
    pre = aggregate(hours[:PRE_NY_HOURS])
    other = aggregate(paired_hours[:PRE_NY_HOURS])
    last = dict(base, status="no_hourly_reclaim")
    # Exclude the M5 and H1 candles that close at 11:00.
    last_count = PER_HOUR + (close-opening)//STEP - 1
    for offset in range((close-opening)//HOUR - 1):
        n = PRE_NY_HOURS + offset + 1
        start = (1+offset)*PER_HOUR
        end = start+PER_HOUR
        if len(hours)<n or available<end:
            break
        ref, raid = hours[n-2:n]
        side = sweep(raid, ref)
        if not side:
            continue
        h4 = h4_reclaim(hours[:n], side)
        case = dict(base, direction="long" if side==1 else "short", reference=ref.record(),
                    raid=raid.record(), intermediate=raid.t+HOUR, previous=previous.record())
        if not breached(aggregate(hours[:n]), previous, side) or not h4:
            last = dict(case, status="no_daily_or_h4_sweep")
            continue
        case["h4"] = h4
        # Require a shift after the final sweep extreme, even if it precedes H1 close.
        low_or_high = extreme(raid, side)
        idx = max(i for i in range(start, end) if extreme(five[i], side)==low_or_high)
        case.update(sweep=five[idx].t, stop=low_or_high-side)
        last = dict(case, status="no_shift_or_smt")
        def smt_upto(count):
            return divergence(pre, other, five[PER_HOUR:count], paired_five[PER_HOUR:count], side)

        for i in range(idx+1, min(end+PER_HOUR, available, last_count)):
            if i>=end and breached(five[i], raid, side):
                break
            signal = shift(five[:i], five[i], side)
            if not signal:
                continue
            mode, level, source = signal
            armed_index = max(i+1, end)
            if side*(five[armed_index-1].c-level)<=0 or side*(level-case["stop"])<=0:
                continue
            # SMT must already be observable before the trigger candle and still hold at arming.
            prior = smt_upto(i)
            current = smt_upto(armed_index)
            if not prior or not current or prior["leader"] != current["leader"]:
                continue
            order = dict(case, trigger=mode, level_time=source, confirmed=five[i].t+STEP,
                         armed=five[armed_index-1].t+STEP, entry=level,
                         target=level+2*(level-case["stop"]),
                         smt=dict(event=dict(confirmed_at=five[i].t, **prior), at_arm=current))
            deadline = (hours[0].t+86400-EXIT_LEAD)*1000
            return execute(order, quotes, deadline, gap, entry_end=close*1000)
    if available < last_count:
        return dict(last, status="data_gap")
    return last
