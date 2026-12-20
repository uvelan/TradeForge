"""Point-in-time reward estimates and minute-close risk decisions for replay."""
from statistics import median

from .agent_replay import MINUTE


def _fx_probe(window, sign, unit, cost):
    """Sample directional follow-through with symmetric rules for longs and shorts.

    Probe thresholds limit the influence of short spikes on selection. Actual
    positions use the original breakout level, not the probe thresholds.
    """
    opening = window[0][1]
    for i, bar in enumerate(window[:-1]):
        move = sign*(bar[4]-opening)*unit
        if move <= -cost or move >= 2*cost:
            return sign*(window[i+1][1]-opening)*unit
    return sign*(window[-1][4]-opening)*unit


def screen(session, i, side, proof, quantity, horizon, *, targeted=False, adaptive=False):
    """Use the prior four complete, disjoint holding periods ending at the signal."""
    bars = session["bars"]
    first = i+1-4*horizon
    if first < 0 or bars[i][0]-bars[first][0] != (4*horizon-1)*MINUTE:
        return "reward_history"
    fx = session["venue"] == "FX"
    sign = 1 if side == "BUY" else -1
    unit = quantity*100//session["scale"]
    cost = proof["estimate"]
    risk = max(unit, cost)
    returns, bounds = [], []
    for start in range(first,i+1,horizon):
        window = bars[start:start+horizon]
        if fx:
            returns.append(_fx_probe(window,sign,unit,risk))
            bounds.append((max(r[2] for r in window)-min(r[3] for r in window))*unit)
        else:
            returns.append((window[-1][4]-window[0][1])*unit)
            bounds.append(max(0,max(r[4] for r in window)-window[0][1])*unit)
    average = sum(returns)//4
    cap = int(median(bounds))//(2 if fx else 1)
    expected = min(average,cap)-cost
    minimum = max(unit, cost if fx else (cost+3)//4)
    if (targeted or adaptive) and fx and len(proof["support"]) == 3:
        minimum = max(unit, (3*cost+1)//2)
    if adaptive:
        # Freeze the target at entry. Both range and costs are in minor
        # currency units for the entire position, independent of future bars.
        if not fx and proof["clearance"] < cost:
            minimum = max(unit, (cost+1)//2)
        target = cost + minimum
        if fx:
            target = max(target, (3*proof["typical_range"]*unit+3)//4)
        proof["gross_target"] = target
    proof.update(expected_net=expected, minimum_net=minimum, average_move=average, reward_cap=cap)
    if expected < minimum:
        return "reward"


def evaluate(session, i, side, proof, quantity, horizon, *, targeted=False):
    """Early decisions fill at the next minute open. Time expiry uses the final close."""
    bars = session["bars"]
    at = bars[i][0]+MINUTE
    event = dict(at=at, side=side)
    sign = 1 if side == "BUY" else -1
    unit = quantity*100//session["scale"]
    risk = max(unit, proof["estimate"])
    peak = 0
    for held in range(1,horizon+1):
        j = i+held
        if j >= len(bars) or bars[j][0] != at+(held-1)*MINUTE:
            break
        opening, mark = bars[i+1][1], bars[j][4]
        move = (mark-opening)*unit*sign
        peak = max(peak,move)
        reason = None
        if held == horizon:
            reason = "time"
        elif targeted and "gross_target" in proof and move >= proof["gross_target"]:
            reason = "target"
        elif session["venue"] == "FX":
            if targeted and peak > risk and move <= risk:
                reason = "protect"
            elif sign*(mark-proof["edge"]) <= 0:
                reason = "breakout"
        elif move <= -risk:
            reason = "stop"
        elif targeted and "gross_target" not in proof and 4*move >= 5*risk:
            reason = "target"
        elif not targeted and peak >= 2*risk and peak-move >= risk:
            reason = "trail"
        if not reason:
            continue
        closing = mark
        if reason != "time":
            if j+1 >= len(bars) or bars[j+1][0] != at+held*MINUTE:
                break
            closing = bars[j+1][1]
        event.update(opening=opening, closing=closing, bps=sign*(closing-opening)*10000/opening,
                     held=held, exit_reason=reason, exit_mark=mark)
        return event
    return dict(event, skip="Gap or session end")
