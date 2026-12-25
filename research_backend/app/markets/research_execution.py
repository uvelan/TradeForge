"""Synthetic intraday replay of one historical cash signal. No broker or account access."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from . import research_costs as costs
from .company_evidence import Venue
from .contracts import IST, Input, MarketSide, check, valid_symbol


def _day(ms):
    return datetime.fromtimestamp(ms // 1000, IST).date()


class Plan(Input):
    decision_id: str = Field(min_length=1, max_length=128)
    venue: Venue
    symbol: str
    side: MarketSide
    quantity: int = Field(gt=0, le=1_000_000)
    decision_ms: int = Field(ge=0)
    entry_until_ms: int
    exit_ms: int
    close_ms: int = Field(le=4_102_444_800_000)
    lower_paise: int = Field(gt=0)
    upper_paise: int = Field(gt=0)
    latency_ms: int = Field(default=0, ge=0)
    participation_bp: int = Field(default=100, gt=0, le=10_000)
    slippage_bp: int = Field(default=0, ge=0, lt=10_000)
    short_status: Literal["FORBIDDEN", "ASSUMED", "ELIGIBLE"] = "FORBIDDEN"
    score: int = 0
    cancel_ms: int | None = None
    force_ms: int | None = None
    stop_paise: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def boundaries(self):
        if not valid_symbol(self.venue, self.symbol) or self.lower_paise > self.upper_paise:
            raise ValueError("Invalid cash instrument or price band")
        if not (self.decision_ms < self.entry_until_ms <= self.exit_ms < self.close_ms
                and _day(self.decision_ms) == _day(self.close_ms)):
            raise ValueError("Expected one ordered intraday session")
        if self.cancel_ms is not None and not self.decision_ms <= self.cancel_ms <= self.entry_until_ms:
            raise ValueError("Cancellation outside entry window")
        if self.force_ms is not None and not self.entry_until_ms <= self.force_ms < self.close_ms:
            raise ValueError("Forced close outside exit window")
        return self


class Quote(Input):
    """One best bid/offer update. Volume is newly traded units since the prior update."""

    venue: Venue
    symbol: str
    at_ms: int = Field(ge=0)
    bid_paise: int | None = Field(gt=0)
    ask_paise: int | None = Field(gt=0)
    bid_qty: int = Field(ge=0)
    ask_qty: int = Field(ge=0)
    volume: int = Field(ge=0)
    phase: Literal["CONTINUOUS", "AUCTION", "HALTED", "CLOSED"] = "CONTINUOUS"


def _rejection(plan, allow_assumed):
    if plan.side == "SELL":
        if plan.short_status == "FORBIDDEN":
            return "SHORT_FORBIDDEN"
        if plan.short_status == "ASSUMED" and not allow_assumed:
            return "SHORT_UNVERIFIED"
    if plan.decision_ms + plan.latency_ms >= plan.entry_until_ms:
        return "ENTRY_LATENCY"
    return None


def rank(plans: Sequence[Plan], *, direction="MIXED", slots=1, allow_assumed=False) -> list[Plan]:
    """Allocate a single decision clock. Eligibility and direction precede the slot cap."""
    sides = {"MIXED": ("BUY", "SELL"), "LONG_ONLY": ("BUY",), "SHORT_ONLY": ("SELL",)}
    check(direction in sides and type(slots) is int and slots > 0, "Invalid direction or slot count")
    check(len({p.decision_ms for p in plans}) <= 1, "Rank one decision clock at a time")
    check(len({p.decision_id for p in plans}) == len(plans), "Duplicate decision")
    eligible = [p for p in plans if p.side in sides[direction] and not _rejection(p, allow_assumed)]
    return sorted(eligible, key=lambda p: (-p.score, p.decision_id))[:slots]


def _book_issue(plan, quote):
    if quote.phase != "CONTINUOUS":
        return "MARKET_PHASE"
    if not quote.bid_paise or not quote.ask_paise or quote.bid_paise > quote.ask_paise:
        return "INVALID_QUOTE"
    if quote.bid_paise < plan.lower_paise or quote.ask_paise > plan.upper_paise:
        return "PRICE_BAND"
    return None


def _match(plan, quote, side, remaining):
    issue = _book_issue(plan, quote)
    if issue:
        return None, issue
    buy = side == "BUY"
    price = quote.ask_paise if buy else quote.bid_paise
    slip = (price * plan.slippage_bp + 9999) // 10_000
    if not plan.lower_paise <= price + (slip if buy else -slip) <= plan.upper_paise:
        return None, "PRICE_BAND"
    depth = quote.ask_qty if buy else quote.bid_qty
    if not depth:
        return None, "NO_DEPTH"
    quantity = min(remaining, depth, quote.volume * plan.participation_bp // 10_000)
    if not quantity:
        return None, "PARTICIPATION_LIMIT"
    return costs.Fill(quantity=quantity, reference_paise=price), None


def simulate(plan: Plan, quotes: Sequence[Quote], tariffs: Sequence[costs.ResearchTariff] = (),
             *, allow_assumed=False) -> dict:
    """Replay a single order and its opposite leg. All deadlines are exclusive.
    Cancellation removes unfilled entry units only. A failed exit carries open risk.
    """
    check(len(quotes) <= 20_000, "Quote replay limit exceeded")
    previous = -1
    for q in quotes:
        check((q.venue, q.symbol) == (plan.venue, plan.symbol), "Quote instrument mismatch")
        check(q.at_ms > previous, "Duplicate or reversed quote time")
        previous = q.at_ms

    events = []
    entry_side = plan.side
    exit_side = "SELL" if entry_side == "BUY" else "BUY"
    stop = plan.entry_until_ms if plan.cancel_ms is None else plan.cancel_ms
    trigger, cause = plan.exit_ms, "SCHEDULED"
    if plan.force_ms is not None and plan.force_ms <= trigger:
        trigger = plan.force_ms
        cause = "FORCED_COVER" if entry_side == "SELL" else "FORCED_EXIT"
    entered = closed = 0
    entry, exit_fills = [], []
    failure = _rejection(plan, allow_assumed)
    entry_reason, exit_reason = "NO_ENTRY_QUOTE", "NO_EXIT_QUOTE"
    if not failure:
        for q in quotes:
            if q.at_ms < plan.decision_ms + plan.latency_ms:
                continue
            if q.at_ms >= plan.close_ms:
                break
            if entered and plan.stop_paise is not None and q.at_ms < trigger and not _book_issue(plan, q):
                crossed = q.bid_paise <= plan.stop_paise if entry_side == "BUY" else q.ask_paise >= plan.stop_paise
                if crossed:
                    trigger, cause = q.at_ms, "STOP"
                    stop = min(stop, trigger)
            if q.at_ms < stop and entered < plan.quantity:
                fill, entry_reason = _match(plan, q, entry_side, plan.quantity - entered)
                if fill:
                    entry.append((q.at_ms, fill))
                    entered += fill.quantity
            elif entered > closed and q.at_ms >= trigger + plan.latency_ms:
                fill, exit_reason = _match(plan, q, exit_side, entered - closed)
                if fill:
                    exit_fills.append((q.at_ms, fill))
                    closed += fill.quantity
                    if closed == entered:
                        break

    def price(leg, side, fills):
        if not fills:
            return None
        order = costs.Order(day=_day(plan.decision_ms), venue=plan.venue, product="INTRADAY",
                            side=side, fills=[f for _, f in fills], slippage_bp=plan.slippage_bp,
                            spread_embedded=True)
        receipt = costs.price_order(order, tariffs, strict=bool(tariffs))
        for (at, _), priced in zip(fills, receipt["fills"], strict=True):
            events.append(dict(kind=leg, at_ms=at, side=side, **priced))
        return receipt

    first = price("ENTRY_FILL", entry_side, entry)
    if failure:
        status, reason = "REJECTED", failure
        events.append(dict(kind=status, at_ms=plan.decision_ms, reason=reason))
    elif not entered:
        cancelled = plan.cancel_ms is not None
        status, reason = ("CANCELLED", "ENTRY_CANCELLED") if cancelled else ("REJECTED", entry_reason)
        events.append(dict(kind=status, at_ms=stop, reason=reason))
    else:
        if entered < plan.quantity:
            events.append(dict(kind="ENTRY_CANCEL", at_ms=stop, quantity=plan.quantity - entered))
        events.append(dict(kind=cause, at_ms=trigger, quantity=entered))
        if entered > closed:
            status, reason = "UNRESOLVED", exit_reason or "PARTIAL_EXIT"
        else:
            status, reason = "SETTLED", None
    last = price("EXIT_FILL", exit_side, exit_fills)
    if status == "UNRESOLVED":
        events.append(dict(kind=status, at_ms=plan.close_ms, quantity=entered - closed, reason=reason))
    return {
        "decision_id": plan.decision_id, "status": status, "reason": reason,
        "short_status": plan.short_status if entry_side == "SELL" else None,
        "entered_qty": entered, "closed_qty": closed, "open_qty": entered - closed,
        "entry": first, "exit": last, "events": events,
        "net_paise": first["cash_flow_paise"] + last["cash_flow_paise"] if status == "SETTLED" else None,
        "synthetic": True, "order_authority": False, "promotion": "BLOCKED",
    }
