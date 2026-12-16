"""Long-only, unleveraged daily research. Decisions at the close, entries at the next open."""
from collections import deque
from math import floor, isfinite
from typing import Literal

from pydantic import Field, model_validator

from .contracts import Input, check, digest
from .daily_history import civil

VERSION = 2


class Rules(Input):
    method: Literal["SMA", "BREAKOUT"] = "SMA"
    fast: int = Field(default=10, ge=1, le=499)
    slow: int = Field(default=30, ge=2, le=500)
    capital: float = Field(default=100000, ge=1, le=1e12, allow_inf_nan=False)
    allocation: float = Field(default=100, gt=0, le=100, allow_inf_nan=False)
    account: Literal["QUOTE", "USD"] = "QUOTE"
    financing_bps: float = Field(default=0, ge=0, le=5000, allow_inf_nan=False)
    lot: int = Field(default=1, ge=1, le=1000000)
    fee_bps: float = Field(default=5, ge=0, le=500, allow_inf_nan=False)
    slippage_bps: float = Field(default=0, ge=0, le=500, allow_inf_nan=False)
    spread_bps: float = Field(default=0, ge=0, le=500, allow_inf_nan=False)
    sell_bps: float = Field(default=0, ge=0, le=500, allow_inf_nan=False)
    minimum: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)

    @model_validator(mode="after")
    def periods(self):
        if self.fast >= self.slow:
            raise ValueError("Fast period must be smaller than slow period")
        return self


def positions(bars, rules):
    """Output at i uses prices strictly before open i. Last value is the latest close signal."""
    states = [False]
    sums = [0.]
    highs, lows = deque(), deque()
    for i, bar in enumerate(bars):
        sums.append(sums[-1]+bar["close"])
        active = False
        if rules.method == "SMA":
            if i+1 >= rules.slow:
                fast = (sums[-1]-sums[-1-rules.fast])/rules.fast
                slow = (sums[-1]-sums[-1-rules.slow])/rules.slow
                active = fast > slow
        else:
            if i >= rules.slow:
                active = (bar["close"] >= lows[0][1] if states[-1] else bar["close"] > highs[0][1])
            for window, key, n, sign in ((highs, "high", rules.slow, 1), (lows, "low", rules.fast, -1)):
                while window and sign*window[-1][1] <= sign*bar[key]:
                    window.pop()
                window.append((i, bar[key]))
                if window[0][0] <= i-n:
                    window.popleft()
        states.append(active)
    return states


def simulate(bars, states, rules, start, end, *, benchmark=False, ledger=True):
    cash = peak = rules.capital
    qty = costs = dd = misses = count = wins = 0
    trades, curve = [], []
    fee, extra = rules.fee_bps/10000, rules.sell_bps/10000
    friction = (rules.slippage_bps + rules.spread_bps/2)/10000
    # USD-base FX positions settle quote P&L back to USD at the applicable bar.
    # Do not convert the notional twice or use the exit price for entry sizing.
    inverse = rules.account == "USD"
    accrued = 0.
    for i in range(start, end):
        bar = bars[i]
        if qty and rules.financing_bps:
            nights = (civil(bar["date"])-civil(bars[i-1]["date"])).days
            carry = qty*(1 if inverse else bars[i-1]["close"])*rules.financing_bps*nights/3650000
            accrued += carry
            cash -= carry
        want = benchmark or states[i]
        if want and qty == 0:
            price = bar["open"]*(1+friction)
            conversion = bar["open"] if inverse else 1
            unit = price/conversion
            budget = cash*rules.allocation/100
            lots = floor(min((budget-rules.minimum)/unit, budget/(unit*(1+fee)))/rules.lot)
            if lots < 1:
                misses += 1
            else:
                qty = lots*rules.lot
                check(qty <= 2**53-1, "Position exceeds supported quantity")
                accrued = 0.
                entry_fee = max(rules.minimum, qty*unit*fee)
                paid = qty*unit+entry_fee
                cash -= paid
                entry, entry_price = bar["date"], price
                entry_cost = entry_fee+qty*(price-bar["open"])/conversion
        if qty and (not want or i == end-1):
            terminal = bool(want)
            raw = bar["close"] if terminal else bar["open"]
            price = raw*(1-friction)
            conversion = raw if inverse else 1
            value_out = qty*price/conversion
            exit_fee = max(rules.minimum, value_out*fee)+value_out*extra
            trading_pnl = qty*(price-entry_price)/conversion-entry_fee-exit_fee
            cash += paid+trading_pnl
            cost = entry_cost+exit_fee+qty*(raw-price)/conversion+accrued
            pnl = trading_pnl-accrued
            costs += cost
            count += 1
            wins += int(pnl > 0)
            if ledger:
                trades.append(dict(entry=entry, exit=bar["date"], buy=entry_price, sell=price, units=qty,
                                   costs=cost, financing=accrued, pnl=pnl, net=pnl/paid, end=terminal))
            qty = 0
        value = cash
        if qty:
            value += paid-entry_fee+qty*(bar["close"]-entry_price)/(bar["close"] if inverse else 1)
        check(isfinite(value) and 0 < value <= 1e20, "Result outside numeric limits. Check prices and costs.")
        peak = max(peak, value)
        dd = max(dd, 1-value/peak)
        if ledger:
            curve.append(value)
    return dict(first=bars[start]["date"], last=bars[end-1]["date"], net=cash/rules.capital-1,
                drawdown=dd, costs=costs, count=count, wins=wins, missed=misses, curve=curve, trades=trades)


def signal(source, rules, index, rule_id=None):
    bars = source["data"]["bars"]
    warm = rules.slow + int(rules.method == "BREAKOUT")
    check(warm <= index+1 <= len(bars), "Insufficient history through the selected decision date")
    visible = bars[:index+1]
    states = positions(visible, rules)
    state = ("ENTER" if states[-1] else "EXIT") if states[-1] != states[-2] else ("HOLD" if states[-1] else "FLAT")
    return dict(source=source["id"], rule_id=rule_id, rules=rules.model_dump(), cutoff=visible[-1]["date"],
                close=visible[-1]["close"], status=state, version=VERSION, visible_hash=digest(visible),
                summary=state+" · "+visible[-1]["date"])


def walk_forward(bars, rules, pivot, window, train):
    """Select periods on trailing data only, then test the chosen pair on unseen opens."""
    check(pivot >= train + rules.slow + int(rules.method == "BREAKOUT"),
          "Reserve a later holdout or shorten the training window to leave room for warm-up")
    candidates = [rules]
    for n in (max(1, rules.fast//2), min(rules.slow-1, rules.fast*2)):
        if all(r.fast != n for r in candidates):
            candidates.append(rules.model_copy(update={"fast":n}))
    signals = [positions(bars, r) for r in candidates]
    check(len(bars)*train/window <= 2_000_000, "Reduce training length or increase the test window")
    results = []
    for i in range(pivot, len(bars), window):
        scores = [simulate(bars, states, r, i-train, i, ledger=False)["net"]
                  for r, states in zip(candidates, signals)]
        winner = scores.index(max(scores))
        chosen = candidates[winner]
        sample = simulate(bars, signals[winner], chosen, i, min(i+window,len(bars)), ledger=False)
        results.append(dict(sample, fast=chosen.fast, slow=chosen.slow, train_net=scores[winner],
                            train_first=bars[i-train]["date"], train_last=bars[i-1]["date"]))
    return results


def run(source, rules, holdout=None, window=63, rule_id=None, train=None):
    if rules.account == "USD":
        check(source["venue"]=="FX" and source["symbol"].startswith("USD"),
              "USD conversion requires a USD-base pair. Use quote currency for all other instruments.")
    bars = source["data"]["bars"]
    start = rules.slow + int(rules.method == "BREAKOUT")
    end = len(bars)
    check(start < end, f"Need at least {start+1} bars for this rule")
    states = positions(bars, rules)
    result = simulate(bars, states, rules, start, end)
    result["benchmark"] = simulate(bars, states, rules, start, end, benchmark=True, ledger=False)["net"]
    test = None
    if holdout:
        civil(holdout)
        pivot = next((i for i, b in enumerate(bars) if b["date"] >= holdout), end)
        check(start < pivot < end, "Reserve at least one tradable day on both sides of the holdout")
        test = dict(development=simulate(bars, states, rules, start, pivot, ledger=False),
                    holdout=simulate(bars, states, rules, pivot, end, ledger=False))
    else:
        pivot = start
    folds = [simulate(bars, states, rules, i, min(i+window, end), ledger=False)
             for i in range(pivot, end, window)]
    check(not train or holdout, "Select a holdout date for walk-forward testing")
    walk = walk_forward(bars, rules, pivot, window, train) if train else []
    return dict(train=train, walk=walk, version=VERSION, source=source["id"], rule_id=rule_id, rules=rules.model_dump(),
                currency="USD" if rules.account=="USD" else source["data"]["currency"], holdout=holdout, window=window, periods=test, folds=folds,
                signal=signal(source, rules, end-1, rule_id), result=result,
                summary=f"{rules.method} {rules.fast}/{rules.slow} · {result['net']:.2%} · {result['count']} trades")
