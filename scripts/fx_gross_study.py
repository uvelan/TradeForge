"""Offline, quote-level attribution for fresh FX entry holdouts. No order authority."""

from collections import Counter

from scripts import fx_retest_learning as fx
from scripts.fx_archive_study import sessions
from scripts.fx_score_audit import ROUND_TRIP_CENTS, SLIP_PER_SIDE


def choices(features, quality):
    """Inputs are signed into the candidate direction before selection."""
    if not quality:
        return ()
    x = dict(zip(fx.FEATURES, features, strict=True))
    atr = x["atr"]
    five, fifteen, thirty = x["move5"], x["move15"], x["move30"]
    result = ["screen"]
    # Earlier advance, intervening retracement and a turn back into the trend.
    if thirty - five >= atr and fifteen - five < 0 and five > 0 and x["impulse"] > 0 and x["gap"] <= atr:
        result.append("resume")
    if five > 0 and fifteen > five and thirty > fifteen and x["tick_ratio"] > 1 and x["last_body"] >= 0:
        result.append("expansion")
    return tuple(result)


def attribution(b, a, side, entry, exit_index):
    """USD cents for the fixed micro-lot. Preserve half-cent spread contributions."""
    if side not in (-1, 1) or not 0 <= entry < exit_index < len(b) or len(a) != len(b):
        raise ValueError("Invalid quote indices or side")
    buy_bid, buy_ask = int(b[entry]), int(a[entry])
    end_bid, end_ask = int(b[exit_index]), int(a[exit_index])
    if not (0 < buy_bid <= buy_ask and 0 < end_bid <= end_ask):
        raise ValueError("Invalid prices")
    return dict(
        gross=side * (end_bid + end_ask - buy_bid - buy_ask) / 2,
        spread=(buy_ask - buy_bid + end_ask - end_bid) / 2,
        slip=2 * SLIP_PER_SIDE,
        fees=ROUND_TRIP_CENTS,
    )


def replay(symbol, day, tape, delay):
    if type(delay) is not int or delay not in (250, 500, 1000):
        raise ValueError("Invalid delay")
    t, b, a = tape
    costs = {}

    def capture(minute, side, entry, close):
        if minute in costs:
            raise ValueError("Duplicate execution")
        costs[minute] = dict(
            **attribution(b, a, side, entry, close), opened=int(t[entry]), closed=int(t[close]), delay_ms=delay
        )

    rows = fx.events(symbol, day, t, b, a, delay, strict_cost=True, on_fill=capture)
    for row in rows:
        c = costs.get(row.minute)
        if (c is None) != (row.net is None) or (
            c is not None
            and (
                c["gross"] - c["spread"] - c["slip"] - c["fees"] != row.net
                or c["closed"] != row.end
                or c["closed"] <= c["opened"]
                or c["opened"] < row.at + 100 + delay
            )
        ):
            raise ValueError("Unreconciled execution")
    selected = [choices(r.features, r.quality) for r in rows]
    results = {}
    for arm in ("screen", "resume", "expansion"):
        mask = [arm in options for options in selected]
        attempts, trades = fx.book(rows, mask)
        for trade in trades:
            trade.update(costs[trade["minute"]])
        results[arm] = dict(signals=sum(mask), attempts=attempts, trades=trades)
    return results, [(r.minute, r.features, opts) for r, opts in zip(rows, selected, strict=True)]


def month(folder, period, receipts):
    coverage = {}
    totals = Counter()
    books = {}
    for symbol in fx.PAIRS:
        file = f"Exness_{symbol}_Raw_Spread_{period.replace('-', '_')}.zip"
        for day, tape in sessions(folder / file, symbol, period, receipts[file]):
            key = f"{symbol}/{day}"
            if tape is None:
                coverage[key] = "missing"
                continue
            try:
                base, decisions = replay(symbol, day, tape, 250)
            except ValueError as exc:
                if str(exc) != "Incomplete FX session":
                    raise
                coverage[key] = "incomplete"
                continue
            coverage[key] = "events" if decisions else "empty"
            totals["events"] += len(decisions)
            for delay in (250, 500, 1000):
                if delay == 250:
                    runs = base
                else:
                    runs, other = replay(symbol, day, tape, delay)
                    if other != decisions:
                        raise ValueError("Changed decision under stress")
                for arm, result in runs.items():
                    book = books.setdefault(str(delay), {}).setdefault(arm, dict(signals=0, attempts=0, trades=[]))
                    book["signals"] += result["signals"]
                    book["attempts"] += result["attempts"]
                    book["trades"].extend(result["trades"])
    if not books:
        raise ValueError("No usable coverage")
    return dict(
        diagnostic_only=True,
        order_authority=False,
        execution="strict reservation and fill",
        events=totals["events"],
        coverage=coverage,
        books=books,
    )
