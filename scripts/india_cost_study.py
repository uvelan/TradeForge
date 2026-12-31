"""Fixed offline comparisons for the one-share India diagnostics. No order authority."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from scripts.india_cost_history import history
from scripts.india_protection import CAP_PAISE, cost
from scripts.india_upstox import LISTINGS

POLICIES = ("timer", "cost", "stop20", "without_hdfc", "liquid30", "rules")
SLIPPAGE = (0, 2, 5)
SLOTS = range(30, 345, 5)


def friction(price, bps):
    return (price * bps + 9999) // 10000


def filter_reason(policy, venue, symbol, past):
    """Use only the completed prefix. The range hurdle is a sensitivity, not a forecast."""
    if policy == "cost":
        close = int(past[-1, 4])
        hurdle = cost(venue, close, close) + 2 * friction(close, 2)
        span = int(past[-15:, 2].max()) - int(past[-15:, 3].min())
        if span < 2 * hurdle:
            return "COST_FILTER"
    if policy == "liquid30" and not (past[-30:, 5] > 0).all():
        return "THIN_HISTORY"
    if policy == "without_hdfc" and symbol == "HDFCBANK":
        return "EXCLUSION"
    return None


def exit_price(bars, minute, buy, stop):
    # The close proxy enters at the end of minute i+1. Never use its low to stop out.
    level = buy - buy * 20 // 10000
    for j in range(minute + 2, len(bars)):
        if bars[j, 5] == 0:
            continue
        opening = int(bars[j, 1])
        if j >= minute + 16:
            return j, opening, "TIMER"
        if stop and bars[j, 3] <= level:
            return j, min(opening, level), "STOP"
    return None


@dataclass
class Book:
    venue: str
    policy: str
    slip: int
    losses: int = 0
    peak: int = 0
    unresolved: dict | None = None
    blocks: Counter = field(default_factory=Counter)
    trades: list = field(default_factory=list)

    def session(self, day, opportunities):
        used = set()
        won = False
        last_exit = -1
        for i, symbol, bars, take in opportunities:
            if not take and self.policy != "rules":
                continue
            reason = filter_reason(self.policy, self.venue, symbol, bars[:i+1])
            if self.unresolved:
                reason = "UNRESOLVED"
            elif i + 1 <= last_exit:
                reason = "HELD_OR_COOLDOWN"
            elif won:
                reason = "WIN_LOCK"
            elif len(used) >= 3:
                reason = "ATTEMPTS"
            elif symbol in used:
                reason = "REPEAT"
            if reason:
                self.blocks[reason] += 1
                continue
            if not bars[i+1, 5]:
                self.blocks["NO_PRINT"] += 1
                continue
            price = int(bars[i+1, 4])
            buy = price + friction(price, self.slip)
            debit = self.losses + buy + cost(self.venue, buy, buy)
            if debit > CAP_PAISE:
                self.blocks["CAP"] += 1
                continue
            self.peak = max(self.peak, debit)
            entry = dict(day=str(day), symbol=symbol, minute=i, buy=buy, commitment=debit)
            result = exit_price(bars, i, buy, self.policy == "stop20")
            if result is None:
                self.unresolved = entry
                continue
            last_exit, price, reason = result
            sell = price - friction(price, self.slip)
            if sell <= 0:
                raise ValueError("Exit price below one paisa after slippage")
            fees = cost(self.venue, buy, sell)
            net = sell - buy - fees
            self.losses += max(0, -net)
            if self.losses > CAP_PAISE:
                raise ValueError("Loss limit exceeded")
            self.trades.append(dict(entry, sell=sell, fees=fees, net=net, exit=last_exit, reason=reason))
            used.add(symbol)
            won = net > 0

    def report(self, signals):
        if sum(self.blocks.values()) + len(self.trades) + int(bool(self.unresolved)) != signals:
            raise ValueError("Unreconciled opportunities")
        return dict(**metrics(self.trades), peak=self.peak, losses=self.losses, blocked=dict(self.blocks),
                    unresolved=self.unresolved, trades=self.trades)


def metrics(trades):
    balance = high = drawdown = 0
    for trade in trades:
        balance += trade["net"]
        high = max(high, balance)
        drawdown = max(drawdown, high - balance)
    fees = sum(t["fees"] for t in trades)
    return dict(closed=len(trades), wins=sum(t["net"] > 0 for t in trades), net=balance, fees=fees,
                gross=balance+fees, drawdown=drawdown)


def matched(base, other):
    """Do not count a replacement trade as an improvement to a rejected signal."""
    def index(trades):
        return {(t["day"], t["minute"], t["symbol"]): t for t in trades}

    before, after = index(base), index(other)
    common = sorted(before.keys() & after.keys())
    removed = [t for key, t in before.items() if key not in after]
    added = [t for key, t in after.items() if key not in before]
    return dict(common=len(common), delta=sum(after[k]["net"] - before[k]["net"] for k in common),
                omitted=metrics(removed), added=metrics(added))


def observations(session, coverage):
    opportunities = []
    if not set(session) <= set(LISTINGS):
        raise ValueError("Unknown listing")
    for symbol in LISTINGS:
        stats = coverage[symbol]
        if symbol not in session:
            stats["absent_or_quarantined"] += len(SLOTS)
            continue
        bars, signals = session[symbol]
        if (bars.shape != (360, 6) or bars.dtype != np.int64 or not np.array_equal(bars[:, 0], np.arange(360))
                or (bars[:, 5] < 0).any() or not set(signals) <= set(SLOTS)
                or any(type(i) is not int or type(take) is not bool for i, take in signals.items())):
            raise ValueError("Invalid session")
        prices = bars[bars[:, 5] > 0]
        if ((prices[:, 3] <= 0) | (prices[:, 3] > np.minimum(prices[:, 1], prices[:, 4]))
                | (prices[:, 2] < np.maximum(prices[:, 1], prices[:, 4]))).any():
            raise ValueError("Invalid candle")
        for i in SLOTS:
            if not (bars[i-20:i+1, 5] > 0).all():
                if i in signals:
                    raise ValueError("Signal without continuous history")
                stats["missing_or_zero_volume"] += 1
            elif i not in signals:
                stats["missing_context"] += 1
            else:
                stats["scored"] += 1
                opportunities.append((i, symbol, bars, signals[i]))
    return sorted(opportunities, key=lambda row: row[0])


def study(venue, sessions):
    if venue not in ("NSE", "BSE"):
        raise ValueError("Unknown venue")
    books = {(k, s): Book(venue, k, s) for k in POLICIES for s in SLIPPAGE}
    coverage = defaultdict(Counter)
    first = last = None
    count = signals = scored = 0
    for day, session in sessions:
        if type(day) is not date:
            raise ValueError("Expected a single exchange date per session")
        if last is not None and day <= last:
            raise ValueError("Unordered or repeated session")
        first = first or day
        last = day
        count += 1
        events = observations(session, coverage)
        scored += len(events)
        signals += sum(take for _, _, _, take in events)
        for book in books.values():
            book.session(day, events)
    if not count or not scored:
        raise ValueError("No priced history")
    results = {}
    for (name, slip), book in books.items():
        row = book.report(scored if name == "rules" else signals)
        timer = books["timer", slip]
        row["complete"] = book.unresolved is None
        row["matched"] = None if timer.unresolved or book.unresolved else matched(timer.trades, book.trades)
        row["listings"] = {s: metrics([t for t in book.trades if t["symbol"] == s]) for s in LISTINGS}
        results[f"{name}_{slip}"] = row
    return dict(venue=venue, basis="closed trades only", first=str(first), last=str(last), sessions=count, coverage=coverage, scored=scored,
                signals=signals, no_trade_net=0, results=results, unit="paise", retrospective=True,
                order_authority=False, promoted=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "dataset", "models"):
        parser.add_argument(name, type=Path)
    parser.add_argument("venue", choices=("NSE", "BSE"))
    args = parser.parse_args()
    result = study(args.venue, history(args.raw, args.dataset, args.models, args.venue))
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
