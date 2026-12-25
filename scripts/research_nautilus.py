"""Isolated NSE M1 raw-signal check. Run with Python 3.12 -I and a JSON fixture on stdin.

One independent session per invocation. Historical last trade closes only. No quotes,
spread, queue, slippage, short qualification or portfolio allocation. One simulated
share, one minute of latency, fifteen minutes held and a synthetic dated fee per fill.
Do not pass order schedules, execution labels or private data into this worker.
"""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from importlib.metadata import version

M = 60_000
IST = timezone(timedelta(hours=5, minutes=30))


def validate(job):
    fields = {"symbol", "day", "open_ist", "close_ist", "start", "end", "closed", "actions", "fees", "bars"}
    if set(job) != fields or not re.fullmatch("[A-Z][A-Z0-9]{0,15}", job["symbol"]):
        raise ValueError("Expected a raw NSE session without supplied orders or labels")
    for field, name in (("open_ist", "start"), ("close_ist", "end")):
        dt = datetime.strptime(job["day"] + " " + job[field], "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        if type(job[name]) is not int or int(dt.timestamp() * 1000) != job[name]:
            raise ValueError("Exchange clock and UTC bounds disagree")
    start, end = job["start"], job["end"]
    if start >= end or type(job["closed"]) is not bool or (job["closed"] and job["bars"]):
        raise ValueError("Invalid exchange session")
    prior = start - M
    for b in job["bars"]:
        if len(b) != 6 or not all(type(n) is int for n in b):
            raise ValueError("Raw M1 rows must contain six integers")
        at, o, h, low, c, volume = b
        if not (prior < at < end and at % M == 0 and 0 < low <= min(o, c) <= max(o, c) <= h <= 10**9
                and 0 <= volume <= 10**9):
            raise ValueError("Invalid price, volume or minute order")
        prior = at
    fees = [f["paise"] for f in job["fees"] if f["first"] <= job["day"] < f["until"]]
    if len(fees) != 1 or type(fees[0]) is not int or not 0 <= fees[0] <= 10**6:
        raise ValueError("Require one applicable flat fee in integer paise")
    return fees[0]


def signal(window, action):
    """Independent signal from the actual thirty closed trade bars in a clock slot."""
    if any(b is None for b in window):
        return "MINUTE_GAPS", None
    close = window[-1][4]
    if close > max(b[2] for b in window[:15]):
        side = "BUY"
    elif close < min(b[3] for b in window[:15]):
        side = "SELL"
    else:
        return "INSIDE_RANGE", None
    baseline = sum(b[5] for b in window[15:25])
    if not baseline or round(2 * sum(b[5] for b in window[25:]) / baseline, 5) < 1.2:
        return "WEAK_VOLUME", side
    if any(b[5] < 100 for b in window[25:]):
        return "PARTICIPATION_LIMIT", side
    return ("CORPORATE_ACTION" if action else "SIGNAL"), side


class Session:
    """Drive the clock from actual arrivals. A missing exit keeps the balance unknown."""

    def __init__(self, job):
        self.fee = validate(job)
        self.end = job["end"]
        self.next = job["start"] + M
        self.action = job["day"] in job["actions"]
        self.window, self.rows = [], []
        self.balance = 10_000_000
        self.pending = None

    def advance(self, until, bar=None):
        while self.next <= until:
            at = self.next
            self.next += M
            current = bar if at == until else None
            self.window.append(current)
            if len(self.window) == 30:
                if at < self.end - 30 * M:
                    reason, side = signal(self.window, self.action)
                    state = "NO_ORDER" if reason != "SIGNAL" else "PENDING" if self.balance is not None else "BLOCKED"
                    self.rows.append(dict(cutoff_ms=at, side=side, signal=reason, state=state,
                                          entry_ms=None, price=None, quantity=0, exit_ms=None,
                                          exit_price=None, fee=0, balance=self.balance))
                self.window.clear()
            if not self.rows or self.rows[-1]["state"] != "PENDING":
                continue
            row = self.rows[-1]
            elapsed = at - row["cutoff_ms"]
            if elapsed not in (M, 16 * M):
                continue
            entry = elapsed == M
            if not current or current[5] == 0:
                row["state"] = "NO_ENTRY" if entry else "UNRESOLVED"
                if not entry:
                    self.balance = row["balance"] = None
                continue
            qty = (1 if row["side"] == "BUY" else -1) * (1 if entry else -1)
            self.pending = (at, qty, entry)
            return qty

    def filled(self, at, signed_quantity, price):
        if not self.pending or self.pending[:2] != (at, signed_quantity):
            raise ValueError("Unscheduled, shifted or partial engine execution")
        row = self.rows[-1]
        if self.pending[2]:
            row.update(entry_ms=at, quantity=abs(signed_quantity), price=price, fee=self.fee)
        else:
            self.balance += -signed_quantity * (price - row["price"]) - 2 * self.fee
            row.update(exit_ms=at, exit_price=price, fee=2 * self.fee, balance=self.balance, state="SETTLED")
        self.pending = None


def replay(job):
    from nautilus_trader.backtest.engine import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
    from nautilus_trader.model.currencies import INR
    from nautilus_trader.model.data import Bar, BarType
    from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
    from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
    from nautilus_trader.model.instruments import Equity
    from nautilus_trader.model.objects import Money, Price, Quantity
    from nautilus_trader.trading.strategy import Strategy

    state = Session(job)
    if job["closed"]:
        return []
    venue = Venue("NSE")
    sym = Symbol(job["symbol"])
    instrument = Equity(InstrumentId(sym, venue), sym, INR, 2, Price.from_str("0.01"), Quantity.from_int(1), 0, 0)
    kind = BarType.from_str(f"{instrument.id}-1-MINUTE-LAST-EXTERNAL")

    class Breakout(Strategy):
        def on_start(self):
            self.subscribe_bars(kind)

        def on_bar(self, bar):
            if state.pending:
                raise ValueError("No immediate execution on the specified close")
            at = bar.ts_event // 1_000_000
            values = [int(p.as_decimal() * 100) for p in (bar.open, bar.high, bar.low, bar.close)]
            qty = state.advance(at, [at - M, *values, int(bar.volume)])
            if qty:
                self.submit_order(self.order_factory.market(
                    instrument_id=instrument.id, order_side=OrderSide.BUY if qty > 0 else OrderSide.SELL,
                    quantity=Quantity.from_int(1)))

        def on_order_filled(self, event):
            sign = 1 if event.order_side == OrderSide.BUY else -1
            state.filled(event.ts_event // 1_000_000, sign * int(event.last_qty),
                         int(event.last_px.as_decimal() * 100))

    engine = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=False))
    try:
        engine.add_venue(venue, OmsType.NETTING, AccountType.MARGIN, [Money(100_000, INR)], base_currency=INR)
        engine.add_instrument(instrument)
        events = []
        for ms, *prices, volume in job["bars"]:
            stamp = (ms + M) * 1_000_000
            values = [Price.from_str(f"{p // 100}.{p % 100:02}") for p in prices]
            events.append(Bar(kind, *values, Quantity.from_int(volume), stamp, stamp))
        if events:
            engine.add_data(events)
            engine.add_strategy(Breakout())
            engine.run()
        state.advance(job["end"])
        if state.pending or any(row["state"] == "PENDING" for row in state.rows):
            raise ValueError("Engine left a pending execution")
        return state.rows
    finally:
        engine.dispose()


if __name__ == "__main__":
    print(json.dumps(dict(engine="NautilusTrader", version=version("nautilus_trader"), rows=replay(json.load(sys.stdin)),
                          order_authority=False, promotion="BLOCKED"), allow_nan=False))
