"""Playbook v4 NSE cash research. Bar reachability only, never order or training authority."""

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

import numpy as np
import pandas as pd


def lagged_lists(cash, sessions):
    """Rank prior observations only. A dated EOD F&O match is a membership proxy."""
    dates = pd.Index(sessions)
    if not dates.is_monotonic_increasing or dates.has_duplicates or dates.hasnans:
        raise ValueError("Expected ordered, distinct exchange dates")
    if (cash.duplicated(["date", "key"]).any() or not cash.date.isin(dates).all()
            or not cash.key.str.fullmatch(r"NSE_EQ\|IN[A-Z0-9]{9}[0-9]", na=False).all()):
        raise ValueError("Invalid dated NSE cash identity")
    values = cash[["low", "high", "turnover_inr"]]
    if (not np.isfinite(values).all().all() or (cash.low <= 0).any()
            or (cash.high < cash.low).any() or (cash.turnover_inr < 0).any()):
        raise ValueError("Invalid daily inputs")

    def prior_mean(series):
        panel = series.unstack().reindex(dates)
        return panel.shift(1).rolling(20, min_periods=20).mean()

    raw = cash.set_index(["date", "key"])
    value = prior_mean(raw.turnover_inr)
    adr = prior_mean((raw.high - raw.low) / raw.low)
    eligible = value.where((value >= 1_000_000_000) & (adr >= .015) & (adr <= .045))
    result = {}
    for day, row in eligible.iterrows():
        ranked = row.dropna().sort_index().sort_values(ascending=False, kind="stable")
        result[day] = tuple(ranked.index)
    return result


def watchlist(ranked):
    """Freeze before reading any current-day bar. No replacements for missing bars."""
    return ranked[:5] if len(ranked) >= 3 else ()


def crossing_masks(high, volume, close):
    """Return observed and unresolved five-minute slots for the final session.

    Inputs are the opening high and the last 21 scheduled sessions of 75 slots.
    Each slot needs five valid minutes. Missing slots must be NaN, never compressed.
    Times are IST minutes from midnight. 14:25 is the most optimistic cutoff.
    """
    if volume.shape != (21, 75) or close.shape != (75,):
        raise ValueError("Expected 20 preceding sessions and the current session")
    end = 555 + 5 * np.arange(1, 76)
    allowed = ((600 <= end) & (end < 690)) | ((810 <= end) & (end < 865))
    valid = np.isfinite(volume) & (volume > 0)
    complete = valid[-1] & np.isfinite(close) & (close > 0)
    pair = complete & np.roll(complete, 1) & isfinite(high) & (high > 0)
    crossed = pair & (np.roll(close, 1) <= high) & (close > high)
    history = valid[:-1].all(axis=0)
    strong = volume[-1] >= 1.5 * volume[:-1].mean(axis=0)
    return allowed & crossed & history & strong, allowed & (~pair | (crossed & ~history))


def distance_mask(high, low, opens):
    """Next open diagnostic for the 15 bp sensitivity. Never a trigger input."""
    if opens.shape != (75,) or not (0 < low <= high < float("inf")):
        raise ValueError("Invalid range or open grid")
    price = np.rint(np.roll(opens, -1) * 100.0)
    price[-1] = np.nan
    midpoint = (round(high * 100) + round(low * 100)) / 2
    return np.isfinite(price) & ((price - midpoint) * 10_000 >= 60 * price)


@dataclass(frozen=True)
class Window:
    """All values in IST minutes. The exit allowance must be measured for execution."""
    broker_cutoff: int
    session_cutoff: int
    allowance: int

    def __post_init__(self):
        if any(type(v) is not int or not 0 < v <= 1440
               for v in (self.broker_cutoff, self.session_cutoff, self.allowance)):
            raise ValueError("Positive cutoffs and exit allowance required")

    @property
    def liquidation(self):
        return min(910, self.broker_cutoff, self.session_cutoff) - self.allowance

    def expiry(self, trigger):
        """Exclusive expiry for a new crossing, including the six-candle lifetime."""
        if trigger % 5 or not (600 <= trigger < 690 or 810 <= trigger < 885):
            return None
        end = min(trigger + 30, 690 if trigger < 690 else 885, self.liquidation - 45)
        return end if trigger < end else None


def long_bias(*, prior_high, prior_low, earlier_high, earlier_low, prior_close,
              ema20, at_0930, vwap, sector_rank):
    """Only completed daily observations and the 09:30 Nifty snapshot are eligible."""
    levels = (prior_high, prior_low, earlier_high, earlier_low, prior_close, ema20, at_0930, vwap)
    if (type(sector_rank) is not int or sector_rank not in (1, 2)
            or not all(v is not None and isfinite(v) and v > 0 for v in levels)
            or not prior_low <= prior_close <= prior_high or earlier_low > earlier_high):
        return False
    structure = int(prior_high > earlier_high and prior_low > earlier_low)
    structure -= int(prior_high < earlier_high and prior_low < earlier_low)
    trend = int(prior_close > ema20) - int(prior_close < ema20)
    opening = int(at_0930 > max(prior_close, vwap)) - int(at_0930 < min(prior_close, vwap))
    return structure + trend + opening >= 2


def long_terms(entry, stop, friction, obstacle, budget):
    """Cost-inclusive loss sizing and minimum net 2R target before tick and exposure caps.

    Inputs use Decimal rupees. Friction is the total round-trip amount per share.
    This screen cannot supply fees, available depth or an actual fill.
    """
    if not all(isinstance(v, Decimal) and v.is_finite() and v > 0
               for v in (entry, stop, friction, obstacle, budget)):
        return None
    distance = entry - stop
    if 4 * friction > distance:
        return None
    risk = distance + friction
    target = entry + friction + 2 * risk
    if obstacle < target or budget < risk:
        return None
    return int(budget // risk), target


def capped_quantity(entry, stop, friction, obstacle, *, equity, free_cash, budget,
                    open_risk, sector_risk, overnight=False, through_results=False):
    """Apply concurrent cash, risk and overnight gap caps to a long setup.

    The supplied rupee budget must already include any tighter daily, weekly
    or drawdown limits. Zero means no new risk.
    """
    balances = (equity, free_cash, budget, open_risk, sector_risk)
    if (not all(isinstance(x, Decimal) and x.is_finite() and x >= 0 for x in balances)
            or sector_risk > open_risk or (through_results and not overnight)):
        return 0
    budget = min(budget, equity * Decimal(".0025"))
    remaining = min(budget, equity * Decimal(".04") - open_risk,
                    equity * Decimal(".015") - sector_risk)
    terms = long_terms(entry, stop, friction, obstacle, remaining)
    if terms is None:
        return 0
    capital = min(free_cash, equity * (Decimal(".20") if overnight else 1))
    quantity = min(terms[0], int(capital // (entry + friction)))
    if overnight:
        gap = Decimal(".15") if through_results else Decimal(".05")
        quantity = min(quantity, int((2 * budget) // (entry * gap)))
    return quantity


def exit_reason(*, net_r, stopped, forced, time_check):
    """Primary full-position arm. Call time_check once at 45 minutes or seven sessions.

    A trigger requests liquidation. A priced exit still requires actual execution.
    """
    if stopped:
        return "STOP"
    if forced:
        return "DEADLINE"
    if net_r is None or not isfinite(net_r):
        return "UNPRICED"
    if net_r >= 2:
        return "TARGET"
    if time_check and net_r < .5:
        return "TIME"
    return None
