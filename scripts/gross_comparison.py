"""Paired historical entry research. Values stay in paise or USD cents."""

from collections import Counter
from datetime import date

import numpy as np


def _daily(dates, trades):
    index = {day: i for i, day in enumerate(dates)}
    blocks = np.zeros((len(dates), 3))
    seen = set()
    for t in trades:
        d = t["day"]
        key = (d, t["symbol"], t["minute"])
        if d not in index or key in seen:
            raise ValueError("Unscheduled or duplicate trade")
        seen.add(key)
        fees = [t["fees"], t["slip"], t.get("spread", 0)]
        if not np.isfinite([*fees, t["gross"], t["net"]]).all() or min(fees) < 0 or t["gross"] - sum(fees) != t["net"]:
            raise ValueError("Unreconciled costs")
        blocks[index[d]] += (1, t["gross"], t["net"])
    return blocks


def paired(dates, trades, control):
    """Date-block bootstrap. Retain all symbols and zero-trade dates together."""
    if not dates or list(dates) != sorted(set(dates)) or any(date.fromisoformat(d).isoformat() != d for d in dates):
        raise ValueError("Expected a unique chronological calendar")
    new, old = _daily(dates, trades), _daily(dates, control)
    rng = np.random.default_rng(813)
    counts = rng.multinomial(len(dates), np.full(len(dates), 1 / len(dates)), size=10000)
    a, b = counts @ new, counts @ old
    valid = (a[:, 0] > 0) & (b[:, 0] > 0)

    def interval(values):
        return np.quantile(values, [0.025, 0.975]).tolist() if len(values) else None

    delta = a[valid, 1] / a[valid, 0] - b[valid, 1] / b[valid, 0]
    settlements = Counter()
    for t in trades:
        settlements[t["day"], t["exit"]] += t["net"]
    peak = balance = drawdown = 0
    for key in sorted(settlements):
        balance += settlements[key]
        peak = max(balance, peak)
        drawdown = max(drawdown, peak - balance)
    gross = sum(t["gross"] for t in trades)
    return dict(
        days=len(dates),
        fills=len(trades),
        active_days=int((new[:, 0] > 0).sum()),
        gross=gross,
        gross_per_day=gross / len(dates),
        gross_per_fill=gross / len(trades) if trades else None,
        gross_per_fill_change=(gross / len(trades) - old[:, 1].sum() / len(control)) if trades and control else None,
        delta_per_fill_ci=interval(delta),
        omitted=int((~valid).sum()),
        delta_gross_ci=interval(a[:, 1] - b[:, 1]),
        delta_net_ci=interval(a[:, 2] - b[:, 2]),
        net=balance,
        drawdown=drawdown,
        spread=sum(t.get("spread", 0) for t in trades),
        slip=sum(t["slip"] for t in trades),
        fees=sum(t["fees"] for t in trades),
        wins=sum(t["net"] > 0 for t in trades),
        worst=min((t["net"] for t in trades), default=None),
    )
