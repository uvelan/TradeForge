"""Causal daily and four-hour levels for Midnight External v3."""
from datetime import timedelta

from .midnight_market import stamp


def external_targets(day, minutes, previous, when, side, entry, quote):
    """Return eligible prices and evidence. Never read the in-progress minute's OHLC."""
    midnight = stamp(day)
    opening = stamp(day - timedelta(days=1), 17)
    split = stamp(day - timedelta(days=1), 21)
    last = stamp(day, 1)
    prior_day = day - timedelta(days=3 if day.weekday() == 0 else 1)
    day_close = stamp(prior_day, 17)
    short = side == "short"
    field = "low" if short else "high"
    extreme = min if short else max

    def range_edge(start, end):
        if start >= end or end > when:
            return None
        prices = []
        for t in range(start, end, 60):
            bar = minutes.get(t)
            if bar is None:
                if opening <= t < opening + 300:
                    continue
                return None
            prices.append(bar.l if short else bar.h)
        return extreme(prices) if prices else None

    price = None if previous is None else (previous.l if short else previous.h)
    sources = (
        ("d1_previous", day_close, price),
        ("h4_17_21", split, range_edge(opening, split)),
        ("h4_21_01", last, range_edge(split, last)),
    )
    eligible, evidence = {}, []
    for source, known, price in sources:
        name = f"{source}_{field}"
        # Include the full midnight range even for the H4 bar closing at 01:00.
        start = min(midnight, max(opening, known))
        boundary = range_edge(start, when)
        if boundary is not None and quote is not None and quote["ms"] == when * 1000:
            boundary = extreme(boundary, quote["bid"])
        if price is None or boundary is None or known > when:
            status = "MISSING_HISTORY"
        elif (price >= entry if short else price <= entry):
            status = "WRONG_SIDE"
        elif (price >= boundary if short else price <= boundary):
            status = "TOUCHED_OR_INTERNAL"
        else:
            status = "ELIGIBLE"
            eligible[name] = price
        evidence.append(dict(source=name, known=known, price=price, checked_from=start,
                             through=when, boundary=boundary, status=status))
    return eligible, evidence
