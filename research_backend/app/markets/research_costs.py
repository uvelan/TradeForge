"""Cash research pricing. Each order belongs to one venue trading day (IST)."""

from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import Field

from . import portfolio
from .contracts import Input, MarketSide, check


class ResearchTariff(portfolio.Tariff):
    product: str = Field(min_length=1)
    side: MarketSide


class Fill(Input):
    quantity: int = Field(gt=0)
    reference_paise: int = Field(gt=0)


class Order(Input):
    day: date
    venue: Literal["NSE", "BSE"]
    product: str = Field(min_length=1)
    side: MarketSide
    fills: list[Fill] = Field(min_length=1)
    slippage_bp: int = Field(ge=0, le=10_000)
    spread_embedded: bool


def resolve_tariff(order: Order, tariffs: Sequence[ResearchTariff]) -> ResearchTariff:
    day = order.day.isoformat()
    matches = [
        t for t in tariffs
        if (t.venue, t.product, t.side) == (order.venue, order.product, order.side)
        and t.start <= day <= t.end
    ]
    key = f"{order.venue} {order.product} {order.side} {day}"
    check(matches, f"Missing tariff for {key}", 409)
    check(len(matches) == 1, f"Overlapping tariffs for {key}", 409)
    return matches[0]


def price_order(order: Order, tariffs: Sequence[ResearchTariff], *, strict: bool = True) -> dict:
    """Price the ordered fill prefix. Post only the new increments on each update.

    Supplied tariffs must always resolve. An empty schedule can opt into the
    undated portfolio v1 intraday estimate. Spread is metadata about the reference
    price. No additional spread charge is inferred from missing quote evidence.
    """
    tariff = resolve_tariff(order, tariffs) if strict or tariffs else None
    if tariff is None:
        check(order.product == "INTRADAY", "Undated estimate requires INTRADAY", 409)

    buy = order.side == "BUY"
    sign = 1 if buy else -1
    turnover = slippage = 0
    fees = {}
    fills = []
    for fill in order.fills:
        slip = (fill.reference_paise * order.slippage_bp + 9999) // 10_000
        price = fill.reference_paise + sign * slip
        check(price > 0, "Slippage leaves no positive execution price", 409)
        amount = price * fill.quantity
        turnover += amount
        slippage += slip * fill.quantity
        # Reprice cumulative turnover so the cap and rounding apply once per order.
        cumulative = portfolio.fees(order.venue, buy, turnover, tariff)
        delta = {k: value - fees.get(k, 0) for k, value in cumulative.items()}
        fees = cumulative
        fills.append({
            **fill.model_dump(),
            "price_paise": price,
            "slippage_paise": slip * fill.quantity,
            "fees_paise": delta,
            "cash_flow_paise": -sign * amount - sum(delta.values()),
        })

    return {
        **order.model_dump(mode="json", exclude={"fills"}),
        "tariff": tariff.model_dump() if tariff else None,
        "pricing": "dated_tariff" if tariff else "undated_portfolio_v1_estimate",
        "statement_verified": False,
        "rounding": "Order fees half up to paise, STT half up to rupees, slippage up per share to paise",
        "fills": fills,
        "slippage_paise": slippage,
        "turnover_paise": turnover,
        "fees_paise": fees,
        "cash_flow_paise": -sign * turnover - sum(fees.values()),
    }
