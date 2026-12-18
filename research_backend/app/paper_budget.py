"""Deterministic paper-only limits. Balances, charges and risk use integer minor units."""
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .markets.contracts import Input
from .markets.eligibility import MAX_AGE_MS, Quote
from .markets.instrument_registry import Key

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")]
Amount = Annotated[int, Field(ge=1, le=10**12)]
Stamp = Annotated[int, Field(ge=0, le=2**53-1)]
Caps = dict[Name, Amount]


class Account(Input):
    """One independent simulated pool. Group assignments are pinned at creation."""
    portfolio: Name
    currency: Literal["USD", "INR"]
    capital: Amount
    risk_limit: Amount
    order_risk_limit: Amount | None = None
    daily_loss_limit: Amount | None = None
    drawdown_limit: Amount | None = None
    leverage: int = Field(default=1, ge=1, le=100)
    max_positions: int = Field(default=4, ge=1, le=4)
    min_rr_bps: int = Field(default=10_000, ge=1, le=1_000_000)
    symbol_caps: Caps = Field(default_factory=dict)     # instrument identity -> gross limit
    currency_caps: Caps = Field(default_factory=dict)   # each currency leg -> gross limit
    issuer_caps: Caps = Field(default_factory=dict)
    issuers: dict[Name, Name] = Field(default_factory=dict)  # ISIN -> issuer
    sector_caps: Caps = Field(default_factory=dict)
    sectors: dict[Name, Name] = Field(default_factory=dict)  # ISIN -> sector
    group_caps: Caps = Field(default_factory=dict)
    groups: dict[Key, Name] = Field(default_factory=dict)    # identity -> correlated group

    @model_validator(mode="after")
    def limits(self):
        if self.risk_limit > self.capital:
            raise ValueError("Risk limit exceeds simulated capital")
        return self


class Conversion(Input):
    """Declared valuation only. Both USD and INR have 100 minor units per major unit."""
    evidence: Key
    inr_numerator: Amount
    usd_denominator: Amount
    observed_ms: Stamp
    received_ms: Stamp


class Proposal(Input):
    registry_id: Key
    quote: Quote
    side: Literal["BUY", "SELL"]
    quantity: int = Field(ge=1, le=10_000_000)
    stop: Amount
    target: Amount
    fee_per_side: int = Field(ge=0, le=10**10)
    slippage: int = Field(ge=0, le=10**8)
    expires_ms: Stamp
    conversion: Conversion | None = None
    marks: list[Quote] = Field(default_factory=list, max_length=4)


class Fill(Input):
    """An internal simulator execution, including its own allocated fee exactly once."""
    reservation: Key
    fill_id: Name
    action: Literal["ENTRY", "EXIT"]
    quote: Quote
    quantity: int = Field(ge=1, le=10_000_000)
    price: Amount
    fee: int = Field(ge=0, le=10**10)
    conversion: Conversion | None = None
    marks: list[Quote] = Field(default_factory=list, max_length=4)


class Blocked(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def convert(amount, source, dest, rate, stamp):
    """Floor signed credits and round debits away from zero."""
    if source == dest or amount == 0:
        return amount
    require(rate is not None and {source, dest} == {"USD", "INR"}, "MISSING_CONVERSION")
    require(rate.observed_ms <= rate.received_ms <= stamp
            and stamp - rate.observed_ms <= MAX_AGE_MS, "STALE_CONVERSION")
    n, d = rate.inr_numerator, rate.usd_denominator
    return amount * n // d if source == "USD" else amount * d // n


def value(item, delta, quantity):
    """Native cents for dollar pairs and paise for Indian listings. No float rounding."""
    amount, remainder = divmod(delta * quantity * 100, item["scale"])
    require(not remainder, "INEXACT_PRICE_SCALE")
    return amount


def executable(quote, direction, slip):
    return quote.ask + slip if direction > 0 else quote.bid - slip


def plan(account, item, req, quote, rate, stamp, *, execution=None):
    tick = item["tick_size"]
    require("MARKET" in item["order_types"], "UNSUPPORTED_ORDER_TYPE")
    require(req.quantity % item["quantity_step"] == 0 and
            (item["venue"] != "FX" or req.quantity % 1000 == 0), "QUANTITY_STEP")
    require(not any(n % tick for n in (req.stop, req.target, req.slippage)), "OFF_TICK")
    side = 1 if req.side == "BUY" else -1
    price = executable(quote, side, req.slippage)
    loss = side * (price - req.stop)
    reward = side * (req.target - price)
    require(min(price, req.stop, req.target) > req.slippage and
            loss > quote.ask - quote.bid + req.slippage and reward > 0, "INVALID_LEVELS")
    # Entry already uses the executable side and slippage. Only add the exit slippage.
    def base(amount):
        return convert(amount, item["currency"], account["currency"], rate, stamp)

    # A partial entry can become the entire position if the remainder is cancelled.
    quantity = execution.quantity if execution else req.quantity
    entry_fee = -base(-execution.fee if execution else -req.fee_per_side)
    risk = entry_fee - base(-value(item, loss + req.slippage, quantity) - req.fee_per_side)
    gain = base(value(item, reward - req.slippage, quantity) - req.fee_per_side) - entry_fee
    require(risk > 0 and gain > 0 and gain * 10_000 >= risk * account["min_rr_bps"], "AFTER_COST_RR")
    return dict(side=side, entry=price, planned_rr_bps=reward * 10_000 // loss,
                effective_rr_bps=gain * 10_000 // risk, risk=risk, reward=gain)


def revalue(state, rate, stamp, *, increasing):
    """Recompute encumbrances from residual pending units and FIFO open lots."""
    account = state["account"]
    capital = risk = 0
    buckets = defaultdict(int)
    active = state["pending"].keys() | state["positions"].keys()
    for key in sorted(active):
        pending = state["pending"].get(key)
        pos = state["positions"].get(key)
        spec = pos or pending
        item, side, slip = spec["item"], spec["side"], spec["slippage"]
        native = item["currency"]

        def debit(amount):
            return -convert(-amount, native, account["currency"], rate, stamp)

        gross = loss = entry_fee = impact = 0
        if pending:
            qty = pending["remaining"]
            entry_fee = pending["fee_remaining"]
            mark = pending["quote"]
            close = mark["bid"] if side == 1 else mark["ask"]
            gross += value(item, max(pending["entry"], mark["ask"]), qty)
            impact += value(item, max(0, side * (pending["entry"] - close)), qty)
            loss += value(item, side * (pending["entry"] - spec["stop"]) + slip, qty)
        if pos:
            mark = pos["quote"]
            close = mark["bid"] if side == 1 else mark["ask"]
            for price, qty in pos["lots"]:
                gross += value(item, max(price, mark["ask"]), qty)
                impact += value(item, max(0, side * (price - close)), qty)
                worst = max(0, side * (price - spec["stop"]), side * (price - close))
                loss += value(item, worst + slip, qty)
        leverage = account["leverage"] if item["venue"] == "FX" else 1
        hold = (gross + leverage - 1) // leverage
        # FX margin must still fit after the opening mark. It is not another fee.
        capital += debit(hold) + debit(entry_fee) + (debit(impact) if item["venue"] == "FX" else 0)
        downside = debit(loss + spec["fee_per_side"]) + debit(entry_fee)
        risk += downside
        if not increasing:
            continue
        require(downside <= (account["order_risk_limit"] or account["risk_limit"]), "ORDER_RISK_LIMIT")
        scopes = {"symbol": [item["identity"]], "currency": [native],
                  "group": [account["groups"].get(item["identity"])]}
        if item["venue"] == "FX":
            scopes["currency"].append(item["symbol"][:3])
        else:
            scopes["sector"] = [account["sectors"].get(item["isin"])]
            scopes["issuer"] = [account["issuers"].get(item["isin"])]
        for scope, labels in scopes.items():
            caps = account[scope + "_caps"]
            if caps:
                for label in labels:
                    require(label in caps, "UNKNOWN_" + scope.upper())
                    buckets[scope, label] += debit(gross)
                    require(buckets[scope, label] <= caps[label], scope.upper() + "_LIMIT")
    state.update(capital_held=capital, risk_held=risk)
    if increasing:
        require(not state["unsettled"], "UNSETTLED_BALANCE")
        require(len(active) <= account["max_positions"], "POSITION_LIMIT")
        require(capital <= state["cash"], "CAPITAL_LIMIT")
        require(risk <= account["risk_limit"], "RISK_LIMIT")
        require(risk + max(0, state["day_open"] - state["cash"]) <=
                (account["daily_loss_limit"] or account["risk_limit"]), "DAILY_LOSS_LIMIT")
        require(risk + state["peak"] - state["cash"] <=
                (account["drawdown_limit"] or account["capital"]), "DRAWDOWN_LIMIT")
