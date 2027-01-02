"""Offline USD-quoted FX gap retests. Integer prices in points, P&L in USD cents."""

import math

import numpy as np

from scripts.ai_opportunities import horizon_distance
from scripts.ai_risk import LIMITS
from scripts.execution_learning import FX_LEGACY, FX_STRICT, Event
from scripts.fx_score_audit import ROUND_TRIP_CENTS, SLIP_PER_SIDE, STOP_POINTS

PAIRS = ("AUDUSD", "EURUSD", "GBPUSD", "NZDUSD")
FEATURES = (
    "direction",
    "minute",
    "spread",
    "gap",
    "distance",
    "atr",
    "cost_ratio",
    "impulse",
    "last_body",
    "move5",
    "move15",
    "move30",
    "path_efficiency",
    "tick_ratio",
    "range_position",
)


def _quality_and_ratio(symbol, minute, spread, atr):
    risk = float(horizon_distance(symbol, atr, 1, min(30, 1245 - minute)))
    points = spread + 2 * SLIP_PER_SIDE
    quality = (
        points <= LIMITS["max_cost_r"] * risk
        and 1245 - minute >= 15
        and points + ROUND_TRIP_CENTS <= STOP_POINTS * LIMITS["max_cost_r"]
    )
    return bool(quality), points / risk


def eligible(symbol, minute, spread, atr):
    """Reapply the decision screen to serialized features, including whole-valued floats."""
    if (
        symbol not in PAIRS
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in (minute, spread, atr))
        or not 180 <= minute < 1240
        or minute != int(minute)
        or spread < 0
        or spread != int(spread)
        or atr < 0
    ):
        return False
    return _quality_and_ratio(symbol, minute, spread, atr)[0]


def retest(t, b, a, j, sign, low, high, last, delay, end, *, strict_cost=False, on_fill=None):
    """One timestamped simulation. No reservation, cancelled reservation or closed fill."""
    if type(delay) is not int or delay not in (250, 500, 1000) or sign not in (-1, 1) or high <= low:
        raise ValueError("Invalid execution contract")
    budget = LIMITS["max_cost_r"] * STOP_POINTS - ROUND_TRIP_CENTS - 2 * SLIP_PER_SIDE
    signal = int(t[j]) // 60000 * 60000
    latest = min(signal + 60000, end + 60000 - 300000 - delay)
    width = high - low

    def distance(price):
        return price - high if sign == 1 else low - price

    away = distance(last) > 0
    prev = signal
    for k in range(j, int(t.searchsorted(latest))):
        now, bid, ask = int(t[k]), int(b[k]), int(a[k])
        dist = distance(bid)
        if now - prev > 10000 or dist < -width or ask - bid > width:
            break
        prev = now
        away = away or dist > 0
        if now < int(t[j]) + 100 or dist > 0 or (dist == 0 and not away):
            continue
        if ask - bid > 10 or (strict_cost and ask - bid > budget):
            break
        reserved = (ask if sign == 1 else bid) + sign * SLIP_PER_SIDE
        stop = reserved - sign * STOP_POINTS
        target = reserved + sign * 3 * STOP_POINTS
        n = int(t.searchsorted(now + delay))
        limit = min(now + 30000, end - 240000)
        if n >= len(t) or t[n] >= limit or t[n] - now > 10000:
            return min(now + 10000, limit), None
        bid, ask = int(b[n]), int(a[n])
        entry = (ask if sign == 1 else bid) + sign * SLIP_PER_SIDE
        if (
            ask - bid > min(width, 10)
            or (strict_cost and ask - bid > budget)
            or distance(bid) < -width
            or (entry - reserved) * sign > 0
            or (entry - stop) * sign <= ask - bid + SLIP_PER_SIDE
        ):
            return int(t[n]), None
        exit_side = b if sign == 1 else a
        z = int(t.searchsorted(end))
        if z >= len(t) or t[z] >= end + 60000:
            raise ValueError("Missing closing quote")
        path = exit_side[n + 1 : z]
        hit = ((path - stop) * sign <= 0) | ((path - target) * sign >= 0)
        i = n + 1 + int(hit.argmax()) if hit.any() else z
        # A touch in the entry batch latches protection, but the paper ledger
        # requires a strictly later observation to execute the reduction.
        if t[i] == t[n]:
            i = int(t.searchsorted(t[n], side="right"))
        if on_fill is not None:
            on_fill(n, i)
        return int(t[i]), sign * (int(exit_side[i]) - entry) - SLIP_PER_SIDE - ROUND_TRIP_CENTS
    return None, None


def events(symbol, day, t, b, a, delay=250, *, strict_cost=False, on_fill=None):
    """UTC session with completed minute features and first decision quote only."""
    if (
        symbol not in PAIRS
        or not len(t)
        or any(x.dtype != np.int64 or x.shape != t.shape for x in (t, b, a))
        or np.any(np.diff(t) < 0)
        or np.any(a < b)
        or np.any(b <= 0)
    ):
        raise ValueError("Invalid tape")
    start = int(np.datetime64(day, "ms").astype(np.int64))
    if t[0] < start or t[-1] >= start + 86400000:
        raise ValueError("Mixed dates")
    minutes = (t - start) // 60000
    idx = np.r_[0, np.flatnonzero(np.diff(minutes)) + 1]
    clock = minutes[idx]
    high = np.maximum.reduceat(b, idx)
    low = np.minimum.reduceat(b, idx)
    opening = b[idx]
    close = b[np.r_[idx[1:], len(b)] - 1]
    volume = np.diff(np.r_[idx, len(b)])
    end = start + 1244 * 60000
    if 1244 not in clock or np.count_nonzero((clock >= 180) & (clock <= 1244)) < 1044:
        raise ValueError("Incomplete FX session")
    # Retrospective tape eligibility only. Never price a position over an excessive outage.
    first = start + 180 * 60000
    stop = end + 60000
    session = t[t.searchsorted(first) : t.searchsorted(stop)]
    if np.any(np.diff(np.r_[first, session, stop]) > 180000):
        raise ValueError("Incomplete FX session")
    candidates = np.flatnonzero((low[2:] > high[:-2]) | (high[2:] < low[:-2])) + 2
    rows = []
    for i in candidates:
        m = int(clock[i]) + 1
        if not 180 <= m < 1240 or i < 30 or i + 1 >= len(clock) or clock[i + 1] != m or clock[i - 30] != m - 31:
            continue
        j = int(idx[i + 1])
        if t[j] - start - m * 60000 > 10000:
            continue
        sign = 1 if low[i] > high[i - 2] else -1
        lo, hi = (high[i - 2], low[i]) if sign == 1 else (high[i], low[i - 2])
        spread = int(a[j] - b[j])
        if hi - lo < spread or (b[j] < lo if sign == 1 else b[j] > hi):
            continue
        atr = float((high[i - 13 : i + 1] - low[i - 13 : i + 1]).mean())
        quality, cost_ratio = _quality_and_ratio(symbol, m, spread, atr)
        floor = min(low[i - 29 : i + 1])
        span = max(high[i - 29 : i + 1]) - floor
        path = np.abs(np.diff(close[i - 30 : i + 1])).sum()
        features = (
            sign,
            m,
            spread,
            hi - lo,
            b[j] - hi if sign == 1 else lo - b[j],
            atr,
            cost_ratio,
            sign * (close[i - 1] - opening[i - 1]),
            sign * (close[i] - opening[i]),
            *(sign * (close[i] - close[i - w]) for w in (5, 15, 30)),
            sign * (close[i] - close[i - 30]) / max(1, path),
            volume[i] / volume[i - 20 : i].mean(),
            sign * ((close[i] - floor) / max(1, span) - 0.5),
        )
        done, net = retest(
            t,
            b,
            a,
            j,
            sign,
            int(lo),
            int(hi),
            int(close[i]),
            delay,
            end,
            strict_cost=strict_cost,
            on_fill=None if on_fill is None else lambda n, z, minute=m, side=sign: on_fill(minute, side, n, z),
        )
        policy = FX_STRICT if strict_cost else FX_LEGACY
        rows.append(Event(day, symbol, m, features, quality, net, done, int(t[j]), quote_policy=policy))
    return rows


def book(rows, mask):
    """Apply the historical per-pair attempt, cooldown and win limits."""
    history = {}
    trades = []
    attempts = 0
    for row, take in sorted(zip(rows, mask, strict=True), key=lambda pair: (pair[0].at, pair[0].symbol)):
        if not take or row.end is None:
            continue
        key = row.day, row.symbol
        n, free, won = history.get(key, (0, 0, False))
        if n >= 3 or row.at < free or won:
            continue
        attempts += 1
        history[key] = (n + 1, row.end + 60000, row.net is not None and row.net > 0)
        if row.net is not None:
            trades.append(dict(day=row.day, symbol=row.symbol, minute=row.minute, exit=row.end, net=row.net))
    return attempts, trades
