"""Independent v4 setup observations on closed bars. No orders or return labels."""

from datetime import date, datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from research_backend.app.markets.calendar import resolve_schedule, short_cash_session


def _valid(bars):
    if bars.ndim != 2 or bars.shape[1] != 5:
        raise ValueError("Expected scheduled open/high/low/close/volume rows")
    o, h, low, c, v = bars.T
    return (np.isfinite(bars).all(axis=1) & (low > 0) & (low <= np.minimum(o, c))
            & (np.maximum(o, c) <= h) & (v > 0))


def _true_range(h, low, c):
    prev = np.r_[c[0], c[:-1]]
    return np.maximum(h, prev) - np.minimum(low, prev)


def gap_retests(bars, reclaims, *, target=None):
    """A completed reclaim precedes displacement, third candle and a later midpoint touch.

    The caller supplies indices of confirmed reclaims, never the earlier sweep time.
    An invalid bar breaks continuity. Each reclaim can yield one sequence.
    """
    valid = _valid(bars)
    o, h, low, c, _ = bars.T
    tr = _true_range(h, low, c)
    points = set(reclaims)
    pivot = shift = gap = reclaimed = None
    result = []
    for i in range(len(c)):
        if not valid[i]:
            pivot = shift = gap = reclaimed = None
            continue
        if i >= 4 and valid[i-4:i+1].all() and h[i-2] == max(h[i-4:i+1]):
            pivot = h[i-2]
        if i in points:
            reclaimed, shift, gap = i, None, None
            continue
        if reclaimed is None:
            continue
        if gap is not None:
            if i > gap + 6:
                reclaimed = None
            elif low[i] <= (h[gap-2] + low[gap])/2 <= h[i]:
                if target is None or (h[gap-2] + low[gap])/2 < target:
                    result.append(i)
                reclaimed = None
        elif shift is not None:
            if low[i] > h[i-2]:
                gap = i
            else:
                reclaimed = None
        elif (i >= 15 and pivot is not None and c[i-1] <= pivot < c[i]
              and valid[i-15:i].all() and c[i] > o[i] and c[i] >= h[i] - .25*(h[i]-low[i])
              and h[i]-low[i] >= 1.5*tr[i-14:i].mean()):
            shift = i
    return result


def sweep_reclaims(bars, level, start):
    """A low sweep must close back above the reference within three bars."""
    if not isfinite(level) or level <= 0 or start < 0:
        raise ValueError("Invalid range")
    valid = _valid(bars)
    swept = None
    result = []
    for i in range(start, len(bars)):
        if not valid[i]:
            swept = None
            continue
        if swept is not None and i-swept >= 3:
            swept = None
        if (swept is None and bars[i, 2] < level
                and (i == start or (valid[i-1] and bars[i-1, 3] >= level))):
            swept = i
        if swept is not None and bars[i, 3] > level:
            result.append(i)
            swept = None
    return result


def intraday(bars, prior_volume):
    """Separate B and C masks on a regular 09:15 IST five-minute grid."""
    if bars.shape != (75, 5) or prior_volume.shape != (20, 75):
        raise ValueError("Missing scheduled sessions or slots")
    valid = _valid(bars)
    o, h, low, c, v = bars.T
    clock = 560 + 5*np.arange(75)
    hours = ((600 <= clock) & (clock < 690)) | ((810 <= clock) & (clock < 865))
    hist = np.isfinite(prior_volume).all(axis=0) & (prior_volume > 0).all(axis=0)
    normal = prior_volume.mean(axis=0)
    ready = np.logical_and.accumulate(valid) & hist
    eligible = hours & ready & (v >= 1.5 * normal)
    with np.errstate(invalid="ignore", divide="ignore"):
        vwap = np.cumsum((h + low + c) * v / 3) / np.cumsum(v)
    rejection = ((vwap[1:] > vwap[:-1]) & (vwap[:-1] > o[0]) & (c[:-1] > vwap[:-1])
                 & (low[1:] <= vwap[1:]) & (c[1:] > vwap[1:]) & (c[1:] > o[1:])
                 & hist[1:] & (v[1:] < normal[1:]))
    pullback = np.zeros(75, dtype=bool)
    for i in np.flatnonzero(rejection) + 1:
        # The first break consumes the setup even if its volume fails.
        cutoff = 690 if clock[i] < 690 else 865
        if 690 <= clock[i] < 810:
            continue
        for j in range(i+1, min(i+7, len(h))):
            if clock[j] >= cutoff:
                break
            if h[j] > h[i]:
                pullback[j] = True
                break
    sweep = np.zeros(75, dtype=bool)
    if valid[:6].all():
        reclaims = sweep_reclaims(bars, low[:6].min(), 6)
        if reclaims:
            sweep[gap_retests(bars, reclaims)] = True
    return eligible & pullback, eligible & sweep, ready


def swing(frame, *, prior_week_reclaims=(), results=()):
    """One contiguous dated listing, with known result days and completed-week confirmations.

    Results map gap session dates to the first session when the announcement was
    available. A close observation is never eligible for a same-close fill.
    """
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
        raise ValueError("Invalid session order")
    bars = frame[["open", "high", "low", "close", "shares"]].to_numpy(float)
    if not len(bars) or not _valid(bars).all():
        raise ValueError("Split at missing or invalid sessions")
    o, h, low, c, v = (pd.Series(x, index=frame.index) for x in bars.T)
    sma50, sma150, sma200 = (c.rolling(n).mean() for n in (50, 150, 200))
    trend = (c > sma50) & (sma50 > sma150) & (sma150 > sma200) & (sma200 > sma200.shift())
    height = h.rolling(5).max() / low.rolling(5).min() - 1
    volume = v.rolling(5).mean()

    def shrinking(x):
        return (x.shift(11) > x.shift(6)) & (x.shift(6) > x.shift())

    breakout = ((c > h.shift().rolling(15).max()) & shrinking(height) & shrinking(volume)
                & (v >= 1.5 * v.shift().rolling(50).mean()))
    tr = pd.Series(_true_range(*[x.to_numpy() for x in (h, low, c)]), index=c.index)

    def smooth(x):
        return x.ewm(alpha=1/14, adjust=False, min_periods=14).mean()

    up, down = h.diff(), -low.diff()
    plus = smooth(up.where((up > down) & (up > 0), 0)) / smooth(tr)
    minus = smooth(down.where((down > up) & (down > 0), 0)) / smooth(tr)
    adx = smooth(100 * (plus - minus).abs() / (plus + minus))
    dip = (c < c.shift()) & (v < v.shift().rolling(20).mean())
    length = dip.groupby((~dip).cumsum()).cumsum()
    touch = pd.Series(False, index=c.index)
    for n in (20, 50):
        ema = c.ewm(span=n, adjust=False).mean()
        touch |= (low <= ema) & (h >= ema) & (ema > ema.shift())
    pullback = (length.shift().between(3, 7) & touch.shift(fill_value=False)
                & (adx > 25) & (c > h.shift()))
    weekly = pd.Series(False, index=c.index)
    weekly.iloc[gap_retests(bars, np.flatnonzero(c.index.isin(prior_week_reclaims)))] = True
    pead = pd.Series(False, index=c.index)
    for day, known in dict(results).items():
        if day not in c.index or known is None:
            continue
        i = c.index.get_loc(day)
        if not i or o.iloc[i] <= h.iloc[i-1]:
            continue
        for j in range(i+4, min(i+7, len(c))):
            if low.iloc[i+1:j].min() < o.iloc[i]:
                break
            if c.iloc[j] > h.iloc[i+1:j].max():
                if (known <= c.index[j] and h.iloc[i+1:j].max()-low.iloc[i+1:j].min()
                        <= h.iloc[i]-low.iloc[i]):
                    pead.iloc[j] = True
                break
    return pd.DataFrame({"VCP": trend & breakout, "EMA": trend & pullback,
                         "CRT": trend & weekly, "PEAD": trend & pead}, index=c.index)


def weekly_reclaims(frame, calendar):
    """Confirm a complete swept week only on its last scheduled close."""
    dates = pd.DatetimeIndex(calendar)
    if not dates.is_monotonic_increasing or not dates.is_unique:
        raise ValueError("Unordered calendar")
    data = frame.reindex(calendar)
    group = data.groupby(dates.to_period("W-FRI"))
    week = group.agg({"low": "min", "high": "max", "close": "last"})
    complete = (np.isfinite(data[["high", "low", "close"]]).all(axis=1)
                & (data.low > 0) & data.close.between(data.low, data.high))
    valid = complete.groupby(dates.to_period("W-FRI")).all()
    hit = (valid & valid.shift(fill_value=False) & (week.low < week.low.shift())
           & week.close.between(week.low.shift(), week.high.shift()))
    return [calendar[group.indices[p][-1]] for p in hit.index[hit]]


def btst_end(session):
    """Exclusive decision cutoff for NSE cash stocks with listed derivatives.

    The closing auction took effect on 3 August 2026. Undated observations
    cannot establish that continuous trading extended beyond 15:15 IST.
    """
    if session is None:
        return 915
    schedule = resolve_schedule("NSE", session, None)
    if schedule is None or schedule.closed or short_cash_session(session.isoformat()):
        return 0
    return 925 if session < date(2026, 8, 3) else 915


def btst(minute, close, high, low, volume, previous_volume, oi, previous_oi, *, session=None):
    """Only at a completed snapshot with observable interest in the same contract."""
    fields = (close, high, low, volume, previous_volume, oi, previous_oi)
    return (910 <= minute < btst_end(session) and all(x is not None and isfinite(x) and x > 0 for x in fields)
            and high > low and high >= close >= high - .1*(high-low)
            and volume > previous_volume and oi > previous_oi)


def currency_sweeps(bars, timestamps):
    """Long/short midpoint retests. Inputs must be contiguous five-minute closing times.

    London local 01:00–07:00 defines the Asian range. Never infer the US release
    clock from UK daylight saving. Call currency_lots with dated event instants.
    """
    if len(timestamps) != len(bars) or not len(bars) or not _valid(bars).all():
        raise ValueError("Incomplete currency bars")
    london = ZoneInfo("Europe/London")
    if any(t.utcoffset() is None for t in timestamps):
        raise ValueError("Timezone required")
    times = [t.astimezone(london) for t in timestamps]
    if (times[0].hour != 1 or times[0].minute != 5 or times[0].second or times[0].microsecond
            or times[0].weekday() >= 5 or times[-1].date() != times[0].date()
            or any(b.timestamp() - a.timestamp() != 300 for a, b in zip(times, times[1:]))):
        raise ValueError("Missing Asian range or irregular grid")
    if len(bars) < 72:
        return []
    high, low = bars[:72, 1].max(), bars[:72, 2].min()
    result = []
    for side in ("BUY", "SELL"):
        data = bars.astype(float, copy=True)
        if side == "SELL":
            # Mirror prices about a constant for symmetric bearish structure.
            data[:, :4] = 2 * high - bars[:, [0, 2, 1, 3]]
        reclaims = sweep_reclaims(data, low if side == "BUY" else high, 72)
        for i in gap_retests(data, reclaims, target=high if side == "BUY" else 2*high-low):
            if times[i].hour < 10:
                result.append((i, side, high if side == "BUY" else low))
    return sorted(result)


def currency_lots(at: datetime, releases, *, spread, distance, loss_per_lot, budget, tradable_until):
    """Size an already confirmed currency trigger. None means missing calendar."""
    if (at.utcoffset() is None or releases is None or tradable_until is None
            or tradable_until.utcoffset() is None or at >= tradable_until):
        return 0
    london = at.astimezone(ZoneInfo("Europe/London"))
    if london.weekday() >= 5 or not (7 <= london.hour < 10):
        return 0
    if any(t.utcoffset() is None or abs(t.timestamp()-at.timestamp()) <= timedelta(minutes=30).total_seconds()
           for t in releases):
        return 0
    if (not all(isfinite(x) and x > 0 for x in (distance, loss_per_lot, budget))
            or not 0 <= spread <= distance/10):
        return 0
    return int(budget // loss_per_lot)
