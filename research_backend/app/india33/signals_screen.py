"""Completed regular bars indexed by contiguous session or five-minute slot number.

Daily history must be adjusted to a common basis at the decision cutoff.
Trade prices stay raw. For the momentum comparator use total-return closes.
"""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor, isfinite
from statistics import fmean, median, stdev


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def positive(*values):
    require(all(type(v) is int and v > 0 for v in values), "Positive integer required")


@dataclass(frozen=True)
class Bar:
    slot: int
    opening: int
    high: int
    low: int
    close: int
    volume: int
    complete: bool = True


def validate(bars, count):
    require(len(bars) >= count, "Insufficient completed bars")
    for i, bar in enumerate(bars):
        positive(bar.opening, bar.high, bar.low, bar.close)
        require(
            bar.complete is True
            and type(bar.volume) is int
            and bar.volume >= 0
            and bar.low <= min(bar.close, bar.opening) <= max(bar.close, bar.opening) <= bar.high
            and type(bar.slot) is int
            and bar.slot == bars[0].slot + i,
            "Incomplete or inconsistent history",
        )


def levels(bars, tick, *, new=1, old=1):
    """Raw limit, strictly lower protective tick and exact ATR on the new share basis."""
    positive(tick, new, old)
    validate(bars, 15)
    factor = Fraction(old, new)
    ranges = [
        max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close))
        for a, b in zip(bars[-15:-1], bars[-14:], strict=True)
    ]
    atr = sum(ranges) * factor / 14
    limit = floor((bars[-1].close * factor + atr / 4) / tick) * tick
    stop = (ceil(min(b.low for b in bars[-5:]) * factor / tick) - 1) * tick
    require(atr > 0 and 0 < stop < limit, "Invalid protection")
    return limit, stop, atr


def stress(bars, stop, tick):
    positive(stop, tick)
    require(stop % tick == 0, "Stop off grid")
    validate(bars, 253)
    gaps = sorted(
        max(Fraction(0), Fraction(a.close - b.opening, a.close))
        for a, b in zip(bars[-253:-1], bars[-252:], strict=True)
    )
    shock = max(tick, stop * gaps[ceil(0.99 * 252) - 1])
    return max(0, floor((stop - shock) / tick) * tick)


def band(training, current):
    require(
        len(training) >= 3 and all(isfinite(x) and x > 0 for x in [*training, current]), "Missing training terciles"
    )
    values = sorted(training)
    return sum(current > values[ceil(len(values) * i / 3) - 1] for i in (1, 2))


def momentum(universe):
    """Mean cross-sectional momentum percentile. Equal values share a rank."""
    scores = {}
    for issuer, closes in universe.items():
        if len(closes) < 253 or not all(v and isfinite(v) and v > 0 for v in closes[-253:]):
            continue
        values = []
        for n in (126, 252):
            returns = [closes[i] / closes[i - 1] - 1 for i in range(-n, 0)]
            vol = stdev(returns)
            if vol <= 0:
                break
            values.append((closes[-1] / closes[-n - 1] - 1) / vol)
        if len(values) == 2:
            scores[issuer] = values
    if len(scores) < 2:
        return {}
    ranks = dict.fromkeys(scores, 0.0)
    for i in range(2):
        values = sorted(v[i] for v in scores.values())
        for issuer, pair in scores.items():
            rank = values.index(pair[i]) + (values.count(pair[i]) - 1) / 2
            ranks[issuer] += rank / (2 * (len(values) - 1))
    return ranks


def swing(bars, setup, *, event_clear):
    validate(bars, 50)
    require(setup in ("sma", "breakout", "pullback"), "Unregistered setup")
    if event_clear is not True:
        return False
    close = bars[-1].close
    average = fmean(b.close for b in bars[-50:])
    short = fmean(b.close for b in bars[-20:])
    if setup == "sma":
        return close > average and short > average
    if setup == "breakout":
        return close > max(b.high for b in bars[-21:-1]) and close > average
    return short > fmean(b.close for b in bars[-25:-5]) and bars[-1].low <= short and close > bars[-2].high


def vwap(bars):
    """Typical-price approximation, not a tick-by-tick VWAP."""
    volume = sum(b.volume for b in bars)
    if volume:
        return Fraction(sum((b.high + b.low + b.close) * b.volume for b in bars), 3 * volume)
    return None


def intraday(bars, previous_volumes, sector_return, index_return, *, pullback=False):
    """Returns only a fresh opportunity. Relative inputs are frozen at the break slot."""
    validate(bars, 4)
    require(bars[0].slot == 0, "Opening range missing")
    peak = max(b.high for b in bars[:3])
    low = min(b.low for b in bars[:3])
    i = next((i for i in range(3, len(bars)) if bars[i - 1].close <= peak < bars[i].close), None)
    if i is None or not all(type(v) is int and v >= 0 for v in previous_volumes) or len(previous_volumes) != 20:
        return None
    typical = median(previous_volumes)
    proxy = vwap(bars[: i + 1])
    if not (
        typical
        and proxy
        and bars[i].close > proxy
        and bars[i].volume >= 1.5 * typical
        and sector_return is not None
        and index_return is not None
        and bars[i].close / bars[i - 3].close - 1 > sector_return > index_return
    ):
        return None
    if not pullback:
        return "continuation" if i == len(bars) - 1 else None
    for j in range(i + 1, min(i + 4, len(bars))):
        if 2 * bars[j].close < peak + low:
            break
        if bars[j].low <= peak < bars[j].close and bars[j].close > vwap(bars[: j + 1]):
            return "pullback" if j == len(bars) - 1 else None
    return None
