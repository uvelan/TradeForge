"""Independent, offline NSE and BSE filters for the fixed one-share timer."""

import numpy as np

from scripts.execution_learning import Event
from scripts.india_cost_study import SLOTS, Book, cost, friction
from scripts.india_execution_study import timer_label
from scripts.india_protection import CAP_PAISE

FEATURES = (
    "minute",
    "price",
    "fee_drag",
    "move1",
    "move5",
    "move15",
    "move30",
    "relative_volume",
    "vwap_distance",
    "vwap_change",
    "range_cost",
    "efficiency",
    "body",
    "position",
    "opening_range",
    "turnover",
    "wick",
    "range_acceleration",
)


def signals(venue, bars):
    """Compute from completed minutes. No next-open, future volume or trade outcome."""
    if (
        venue not in ("NSE", "BSE")
        or bars.shape != (360, 6)
        or bars.dtype != np.int64
        or not np.array_equal(bars[:, 0], np.arange(360))
    ):
        raise ValueError("Invalid tape")
    _, o, h, l, c, v = bars.T
    priced = v > 0
    if (
        np.any(v < 0)
        or np.any((l <= 0) & priced)
        or np.any((l > np.minimum(o, c)) & priced)
        or np.any((h < np.maximum(c, o)) & priced)
    ):
        raise ValueError("Invalid OHLCV")
    volume = v.astype(float).cumsum()
    value = (v.astype(float) * c).cumsum()
    vwap = value / np.maximum(volume, 1)
    uninterrupted = np.logical_and.accumulate(priced)
    changes = np.r_[0.0, np.abs(np.diff(c)).cumsum(dtype=float)]
    signals = []
    for i in SLOTS:
        if not uninterrupted[i]:
            break
        price = int(c[i])
        buy = price + friction(price, 2)
        if buy + cost(venue, buy, buy) > CAP_PAISE:
            continue
        drag = cost(venue, price, price) + 2 * friction(price, 2)
        floor = l[i - 14 : i + 1].min()
        span = h[i - 14 : i + 1].max() - floor
        rel = v[i] * 20 / (volume[i - 1] - volume[i - 21])
        turn = (value[i] - value[i - 20]) / 2000
        trend = (price - c[i - 15]) / max(1, changes[i] - changes[i - 15])
        scale = 10000 / price
        recent = h[i - 4 : i + 1].max() - l[i - 4 : i + 1].min()
        features = (
            i,
            price,
            drag * scale,
            *[(price - c[i - j]) * scale for j in (1, 5, 15, 30)],
            rel,
            (price - vwap[i]) * scale,
            (vwap[i] - vwap[i - 15]) * scale,
            span / drag,
            trend,
            (price - o[i]) * scale,
            (price - floor) / max(1, span),
            (price - max(h[:15])) * scale,
            np.log1p(turn),
            (h[i] - max(o[i], price)) * scale,
            recent / max(1, span),
        )
        # Require price room relative to costs, an advancing VWAP and sustained participation.
        quality = span >= 2 * drag and price >= vwap[i] > vwap[i - 15] and rel >= 1 and trend > 0
        signals.append((i, features, bool(quality)))
    return signals


def events(venue, day, symbol, bars):
    out = []
    for i, features, quality in signals(venue, bars):
        result = timer_label(venue, bars, i)
        out.append(Event(day, symbol, i, features, quality, None if np.isnan(result) else result))
    return out


def book(venue, rows, mask, tape, slip=2):
    if venue not in ("NSE", "BSE") or slip not in (2, 5):
        raise ValueError("Invalid execution inputs")
    sessions = {}
    for r, take in zip(rows, mask, strict=True):
        if take:
            sessions.setdefault(r.day, []).append((r.minute, r.symbol, tape[r.day, r.symbol], True))
    ledger = Book(venue, "timer", slip)
    for day in sorted(sessions):
        ledger.session(day, sorted(sessions[day], key=lambda x: x[:2]))
    return ledger.report(sum(map(len, sessions.values())))
