"""Two execution conventions over one paper pool. All prices are scaled integers."""
from typing import Annotated

from pydantic import Field, model_validator

from . import portfolio_risk
from .markets import instrument_registry as registry, portfolio
from .markets.company_evidence import public_reference
from .markets.contracts import Input
from .paper_budget import Account, Fill, Proposal, executable, require
from .paper_goals import Policy

Ticks = Annotated[int, Field(ge=1, le=1_000_000)]


class Lane(Input):
    identity: registry.Key
    quantity: int = Field(ge=1, le=10_000_000)
    stop_ticks: Ticks
    target_ticks: Ticks
    slip_ticks: int = Field(default=1, ge=0, le=100)
    max_spread_ticks: Ticks
    fee_cents_per_lot: int | None = Field(default=None, ge=0, le=10000)
    queue_ahead: int = Field(default=0, ge=0, le=10**8)
    # None selects the cash engine's fixed model v1. A supplied schedule must cover this date.
    tariff: portfolio.Tariff | None = None


class Session(Input):
    account: Account
    goals: Policy | None = None
    revision: registry.Key
    registry_id: registry.Key
    lanes: list[Lane] = Field(min_length=1, max_length=4)
    latency_ms: int = Field(default=250, ge=1, le=60_000)
    expiry_ms: int = Field(default=30_000, ge=2, le=300_000)
    close_before_ms: int = Field(default=60_000, ge=1000, le=3_600_000)
    cutoff_before_ms: int = Field(default=300_000, ge=2000, le=7_200_000)

    @model_validator(mode="after")
    def check(self):
        if len({lane.identity for lane in self.lanes}) != len(self.lanes):
            raise ValueError("Duplicate trading slot")
        if self.latency_ms >= self.expiry_ms or self.close_before_ms >= self.cutoff_before_ms:
            raise ValueError("Check the delay and close policy")
        return self


def validate(lane, item, day):
    require(not item["reasons"] and "MARKET" in item["order_types"], "INELIGIBLE_CONTRACT")
    require(lane.quantity % item["quantity_step"] == 0, "QUANTITY_STEP")
    if item["venue"] == "FX":
        require(item["symbol"] in registry.BASELINE and item["currency"] == "USD"
                and item["scale"] == 100000 and item["lot_size"] == portfolio_risk.LOT
                and 10 % item["tick_size"] == 0 and lane.quantity % portfolio_risk.STEP == 0,
                "UNSUPPORTED_FX_UNITS")
        require(lane.fee_cents_per_lot is not None and lane.tariff is None
                and lane.queue_ahead == 0, "FX_COST_MODEL")
    else:
        require(item["scale"] == 100 and item["currency"] == "INR" and item["lot_size"] == 1
                and lane.fee_cents_per_lot is None, "CASH_CONTRACT")
        if lane.tariff:
            require(public_reference(lane.tariff.reference), "TARIFF_REFERENCE")
            require(lane.tariff.venue == item["venue"] and lane.tariff.start <= day <= lane.tariff.end,
                    "TARIFF_DATE")


def charges(lane, item, side, price, quantity):
    if item["venue"] == "FX":
        return dict(commission=portfolio_risk.fee(lane.model_dump(), quantity))
    return portfolio.fees(item["venue"], side > 0, price * quantity, lane.tariff)


def capacity(lane, view, side, used):
    """Resting depth at an unchanged price cannot be spent twice, even after a restart."""
    if view["item"]["venue"] == "FX":
        return lane.quantity
    row = view["row"]
    price, size = ("ask", "sell_qty") if side > 0 else ("bid", "buy_qty")
    already = used.get("quantity", 0) if used.get("price") == row[price] else 0
    return max(0, (row.get(size) or 0) - lane.queue_ahead - already)


def spread(lane, view):
    quote = view["quote"]
    require(quote.ask - quote.bid <= lane.max_spread_ticks * view["item"]["tick_size"], "SPREAD_LIMIT")


def propose(lane, view, direction, expires, rate, marks):
    spread(lane, view)
    item, quote = view["item"], view["quote"]
    tick = item["tick_size"]
    side = 1 if direction == "BUY" else -1
    slip = tick * lane.slip_ticks
    entry = executable(quote, side, slip)
    stop = entry - side * tick * lane.stop_ticks
    target = entry + side * tick * lane.target_ticks
    require(min(entry, stop, target) > slip and max(entry, stop, target) <= 10**12, "INVALID_LEVELS")
    # The ledger reserves a symmetric bound. Include both possible exit sides of the price range.
    fees = [sum(charges(lane, item, sign, price, lane.quantity).values()) for sign, price in
            ((side, entry), (-side, stop - side * slip), (-side, target - side * slip))]
    require(max(fees) <= 10**10 and slip <= 10**8, "COST_RANGE")
    return Proposal(registry_id=view["registry_id"], quote=quote, side=direction, quantity=lane.quantity,
                    stop=stop, target=target, fee_per_side=max(fees), slippage=slip, expires_ms=expires,
                    conversion=rate, marks=marks)


def execution(lane, view, key, slot, fill_id, rate, *, marks=None, used=None):
    entering = marks is not None
    if entering:
        spread(lane, view)
    side = slot["side"] if entering else -slot["side"]
    qty = slot["remaining"] if entering else slot["quantity"]
    available = capacity(lane, view, side, used or {})
    # Market entry is fill-or-kill. A protective reduction takes whatever is available.
    require(available >= (qty if entering else 1), "INSUFFICIENT_DEPTH")
    qty = min(available, qty)
    price = executable(view["quote"], side, slot["slippage"])
    require(0 < price <= 10**12, "INVALID_LEVELS")
    costs = charges(lane, slot["item"], side, price, qty)
    require(sum(costs.values()) <= 10**10, "COST_RANGE")
    order = Fill(reservation=key, fill_id=fill_id, action="ENTRY" if entering else "EXIT",
                 quote=view["quote"], price=price, quantity=qty, fee=sum(costs.values()),
                 conversion=rate, marks=marks or [])
    return order, costs
