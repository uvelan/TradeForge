"""Tick diagnostics for Midnight research. Keep decision features separate from labels."""
import numpy as np


def liquidity(q, decision, side, plan, cfg):
    """Trailing three minutes through the decision tick, in integer quote points."""
    end = decision * 1000
    start = end - 180000
    a, b = q[:, 0].searchsorted([start, end + 1])
    window = q[a:b]
    if not len(window) or end - window[-1, 0] > cfg["quote_max_age_ms"]:
        raise ValueError("Missing fresh decision quote")
    buy = side == "long"
    price = window[:, 2 if buy else 1]
    times = window[:, 0]
    gaps = np.diff(np.r_[start, times, end])
    changes = np.diff(price)
    return dict(distance=int((price[-1] - plan["entry"]) * (1 if buy else -1)),
                movement=float(np.linalg.norm(changes)), changes=int(np.count_nonzero(changes)),
                seconds=int(np.count_nonzero(np.diff(times // 1000))) + 1,
                gaps=int(np.count_nonzero(gaps > cfg["quote_max_age_ms"])))


def recent_reach(q, decision, side, plan, cfg):
    """Measure executable movement toward the limit over 20 completed M3 windows.

    Use the current distance as a ruler, never as an order. A window contributes
    zero if its starting quote is unusable or if no usable quote follows.
    """
    end = decision * 1000
    ms = q[:, 0]
    start = end - 3600000
    if not len(ms) or ms[0] > start or side not in ("long", "short"):
        raise ValueError("Missing prior hour or invalid side")
    sign = 1 if side == "long" else -1
    prices = q[:, 2 if sign == 1 else 1]
    limit = cfg["quote_max_age_ms"]
    max_spread = min(cfg["spread_max_points"], plan["risk"] * cfg["spread_max_risk_fraction"])
    last = ms.searchsorted(end, side="right") - 1
    if end - ms[last] > limit:
        raise ValueError("Stale decision quote")
    distance = max(0, sign * (prices[last] - plan["entry"]))
    hits = points = 0
    for t in range(start, end, 180000):
        a, b = ms.searchsorted([t + 1, t + 180000])
        opening = q[a - 1]
        if t - opening[0] > limit or not 0 <= opening[2] - opening[1] <= max_spread:
            continue
        spread = q[a:b, 2] - q[a:b, 1]
        blocked = np.flatnonzero((np.diff(ms[a - 1:b]) > limit)
                                 | (spread > max_spread) | (spread < 0))
        if len(blocked):
            b = a + int(blocked[0])
        if b > a:
            excursion = int(np.max(sign * (prices[a - 1] - prices[a:b])))
            points += max(0, excursion)
            hits += int(excursion >= distance)
    return dict(rate=hits / 20, mean_points=points / 20)


def flow_features(coords, flow, *, use_reach=False):
    """Preserve the known age, spread and relative distance from the frozen observation."""
    values = [1, np.log1p(max(0, flow["distance"])) - 3,
              np.log1p(flow["seconds"]) - 4, np.log1p(flow["movement"]) - 3,
              np.log1p(flow["gaps"]), *coords[6:]]
    if use_reach:
        reach = flow["reach"]
        values.extend((reach["rate"], np.log1p(reach["mean_points"]) - 2))
    return np.array(values)


def execution_label(q, decision, side, plan, cfg):
    """First event in the frozen 180-second touch horizon, never an order outcome."""
    start = decision * 1000
    end = start + 180000
    ms = q[:, 0]
    a, b = ms.searchsorted([start + 1, end])
    if a == 0 or b == len(q):
        raise ValueError("Unbracketed retest horizon")
    active = q[a:b]
    limit = cfg["quote_max_age_ms"]
    stale = np.diff(ms[a - 1:b]) > limit
    widths = active[:, 2] - active[:, 1]
    wide = (widths > min(cfg["spread_max_points"], plan["risk"] * cfg["spread_max_risk_fraction"]))
    buy = side == "long"
    hit = active[:, 2] <= plan["entry"] if buy else active[:, 1] >= plan["entry"]
    first = np.flatnonzero(stale | wide | hit)
    if len(first):
        i = first[0]
        reason = "stale" if stale[i] else "spread" if wide[i] else "touch"
    else:
        reason = "stale" if end - ms[b - 1] > limit else "untouched"
    return dict(reason=reason, blocked_touch=bool(hit.any() and reason != "touch"),
                bid_only=bool(buy and not hit.any() and (active[:, 1] <= plan["entry"]).any()))
