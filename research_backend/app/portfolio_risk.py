"""USD paper portfolio. Prices use 1/100000 USD, cash uses cents, quantities use base units."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Symbol = Literal["EURUSD", "GBPUSD"]
LOT = 100_000
STEP = 1000
DAY = 86_400_000
MINUTE = 60_000
POLICY = "BI5_USD_PORTFOLIO_V1"


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Limits(Contract):
    capital_cents: int = Field(ge=10000, le=1_000_000_000)
    trade_bps: int = Field(ge=1, le=200)
    portfolio_bps: int = Field(ge=1, le=1000)
    daily_bps: int = Field(ge=1, le=2000)
    drawdown_bps: int = Field(ge=1, le=5000)
    leverage: int = Field(ge=1, le=100)
    spread_points: int = Field(ge=1, le=1000)
    slippage_points: int = Field(ge=0, le=100)
    fee_cents_per_lot: int = Field(ge=0, le=10000)


class Session(Contract):
    command_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,80}$")
    name: str = Field(min_length=1, max_length=80)
    symbols: list[Symbol] = Field(min_length=1, max_length=2)
    start_ms: int = Field(ge=0, le=32503680000000)
    end_ms: int = Field(ge=0, le=32503680000000)
    limits: Limits
    versions: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def check(self):
        if not 0 < self.end_ms - self.start_ms <= 480 * MINUTE:
            raise ValueError("Select a positive window up to eight hours")
        if len(set(self.symbols)) != len(self.symbols) or len(set(self.versions)) != len(self.versions):
            raise ValueError("Duplicate symbol or version")
        return self


class Order(Contract):
    symbol: Symbol
    side: Literal["BUY", "SELL"]
    kind: Literal["MARKET", "LIMIT", "STOP"]
    price: int | None = Field(None, gt=0, le=100_000_000)
    stop_points: int = Field(ge=1, le=100000)
    target_points: int = Field(ge=1, le=1000000)
    expiry_seconds: int = Field(ge=1, le=86400)
    break_even_points: int = Field(0, ge=0, le=1000000)
    trailing_points: int = Field(0, ge=0, le=100000)
    partial_points: int = Field(0, ge=0, le=1000000)
    partial_bps: int = Field(0, ge=0, lt=10000)
    time_seconds: int = Field(0, ge=0, le=86400)

    @model_validator(mode="after")
    def check(self):
        if (self.kind == "MARKET") != (self.price is None):
            raise ValueError("Only pending orders require a threshold")
        if bool(self.partial_points) != bool(self.partial_bps):
            raise ValueError("Provide both a partial exit threshold and percentage")
        if max(self.break_even_points, self.partial_points) >= self.target_points:
            raise ValueError("Management thresholds must precede the target")
        return self


class Protection(Contract):
    stop: int = Field(gt=0, le=100_000_000)
    target: int = Field(gt=0, le=100_000_000)


class Command(Contract):
    # Exclude absent amendments to preserve existing command hashes.
    protection: Protection | None = Field(None, exclude_if=lambda value: value is None)
    command_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,80}$")
    revision: int = Field(ge=0, le=2**31 - 1)
    action: Literal["ORDER", "CANCEL", "EXIT", "TIGHTEN", "ADVANCE", "RUN", "PAUSE", "HALT", "RETRY"]
    order: Order | None = None
    order_id: str | None = Field(None, max_length=80)
    quantity: int | None = Field(None, ge=STEP, le=10_000_000, multiple_of=STEP)
    seconds: int | None = Field(None, ge=1, le=60)

    @model_validator(mode="after")
    def check(self):
        if (
            (self.action == "ORDER") != (self.order is not None)
            or (self.action == "TIGHTEN") != (self.protection is not None)
            or (self.action in ("CANCEL", "EXIT", "TIGHTEN")) != (self.order_id is not None)
            or (self.action == "ADVANCE") != (self.seconds is not None)
            or (self.action != "EXIT" and self.quantity is not None)
        ):
            raise ValueError("Unexpected or missing command fields")
        return self


def fee(limits, qty):
    return (limits["fee_cents_per_lot"] * qty + LOT - 1) // LOT


def margin(limits, qty, price):
    divisor = STEP * limits["leverage"]
    return (qty * price + divisor - 1) // divisor


def mark(state):
    limits = state["limits"]
    floating = used = risk = gross = 0
    for symbol, p in state["positions"].items():
        quote = state["quotes"][symbol]
        price = quote["bid"] if p["sign"] == 1 else quote["ask"]
        qty = p["quantity"]
        floating += (price - p["entry"]) * p["sign"] * (qty // STEP)
        # Do not release the opening spread as fresh capacity on a losing position.
        exposure = max(0, (price - p["stop"]) * p["sign"], (p["entry"] - p["stop"]) * p["sign"])
        risk += (exposure + limits["slippage_points"]) * (qty // STEP) + fee(limits, qty)
        used += margin(limits, qty, quote["ask"])
        gross += quote["ask"] * (qty // STEP)
    equity = state["cash"] + floating
    return {
        "equity": equity,
        "floating": floating,
        "risk": risk,
        "margin": used,
        "notional": gross,
        "free": equity - used,
        "daily_loss": max(0, state["day_open"] - equity),
        "drawdown": max(0, state["peak"] - equity),
    }


def sign(order):
    return 1 if order["side"] == "BUY" else -1


def execution_price(order, quote, limits):
    price = quote["ask"] if sign(order) == 1 else quote["bid"]
    price += sign(order) * limits["slippage_points"]
    if order["kind"] == "LIMIT":
        price = min(order["price"], price) if sign(order) == 1 else max(order["price"], price)
    return price


def size(state, order, caps, *, filling=False):
    """Compute the largest grid quantity satisfying all budgets, including round-trip costs."""
    limits = state["limits"]
    book = mark(state)
    quote = state["quotes"][order["symbol"]]
    spread = quote["ask"] - quote["bid"]
    price = execution_price(order, quote, limits)
    if not filling and order["price"] is not None:
        price = order["price"] + (sign(order) * limits["slippage_points"] if order["kind"] == "STOP" else 0)
    stop = price - sign(order) * order["stop_points"]
    target = price + sign(order) * order["target_points"]
    if min(price, stop, target) <= limits["slippage_points"]:
        raise ValueError("Invalid entry or protective level")
    if spread > limits["spread_points"]:
        raise ValueError("Spread cap exceeded")
    if spread + limits["slippage_points"] >= order["stop_points"]:
        raise ValueError("Stop inside effective spread")
    capital = book["equity"]
    trade = capital * min(limits["trade_bps"], caps.get("trade", 10000)) // 10000
    exposure = capital * min(limits["portfolio_bps"], caps.get("portfolio", 10000)) // 10000
    daily = state["day_open"] * min(limits["daily_bps"], caps.get("daily", 10000)) // 10000
    draw = state["peak"] * limits["drawdown_bps"] // 10000
    budget = min(trade, min(exposure, daily - book["daily_loss"], draw - book["drawdown"]) - book["risk"])
    loss_points = order["stop_points"] + limits["slippage_points"]

    def estimate(steps):
        qty = steps * STEP
        commission = fee(limits, qty)
        planned = loss_points * steps + 2 * commission
        initial = margin(limits, qty, max(quote["ask"], price + spread))
        impact = (spread + limits["slippage_points"]) * steps + commission
        return planned, initial, impact

    lo, hi = 0, 10_000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        loss, initial, impact = estimate(mid)
        if (
            loss <= budget
            and initial + impact <= book["free"]
            and loss + book["risk"]
            <= (capital - impact) * min(limits["portfolio_bps"], caps.get("portfolio", 10000)) // 10000
        ):
            lo = mid
        else:
            hi = mid - 1
    if not lo:
        raise ValueError("Risk or free margin below one 1,000-unit step")
    if order["partial_bps"] and lo * order["partial_bps"] // 10000 == 0:
        raise ValueError("Partial exit below one 1,000-unit step")
    loss, initial, _ = estimate(lo)
    return {
        "quantity": lo * STEP,
        "entry": price,
        "stop": stop,
        "target": target,
        "risk": loss,
        "budget": budget,
        "margin": initial,
        "pip_value_cents": lo * 10,
    }
