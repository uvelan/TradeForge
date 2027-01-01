"""Offline comparisons against the pinned one-share control. No mutating ledger operations."""

import json
from datetime import date
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Stamp
from ..replay.venues import Session

Venue = Literal["NSE", "BSE"]


class CampaignHead(Record):
    """Frozen per-venue checkpoint. Loss carry excludes today's trades. Extra reserves exclude held shares."""

    venue: Venue
    book: bytes
    minute: Stamp
    symbol: ID
    shares: Stamp
    ceiling_paise: int = Field(ge=0, le=100_000)
    carried_loss_paise: Stamp
    extra_reserve_paise: Stamp
    historically_approved: bool
    halted: bool
    pending_order: bool
    reconciled: bool
    complete_tape: bool


class Quote(Record):
    venue: Venue
    symbol: ID
    listing: str
    source: str
    generation: Stamp
    checked_ms: Stamp
    received_ms: Stamp
    trade_ms: Stamp
    bid: Stamp
    ask: Stamp
    bid_size: Stamp
    ask_size: Stamp
    bid_ms: Stamp | None
    ask_ms: Stamp | None


def _unique(items):
    row = dict(items)
    if len(row) != len(items):
        raise ValueError("Ambiguous frozen ledger")
    return row


def campaign(head: CampaignHead, session: Session, quotes: tuple[Quote, ...], *, cohort, native) -> str:
    """Replay one complete decision tape using scripts.india_protection from the offline caller.

    RECHECK is the incumbent diagnostic result only. It cannot reserve or fill.
    The first eligible ask consumes the comparison, including a cost rejection.
    """
    head = CampaignHead.model_validate(head)
    if not head.reconciled or not head.complete_tape or head.halted or head.shares != 1:
        return "PAUSED"
    book = json.loads(head.book, object_pairs_hook=_unique)
    native.ledger.validate(book)
    decision = book["decisions"].get(f"{head.minute}:{head.symbol}")
    if (
        head.venue != book["venue"]
        or head.venue != session.venue
        or head.symbol != session.symbol
        or not decision
        or decision["state"] != "PENDING"
        or type(book["updated_ms"]) is not int
        or book["updated_ms"] < decision["at"]
    ):
        return "PAUSED"
    if head.pending_order or native.ledger.reserved(book) or book["carry"]:
        return "OCCUPIED"
    if len(native.ledger.pending_signals(book)) != 1:
        return "COMPETING"
    now = book["updated_ms"]
    tape = tuple(Quote.model_validate(q) for q in quotes)
    for quote in tape:
        if (
            quote.checked_ms < now
            or quote.received_ms > quote.checked_ms
            or (quote.venue, quote.symbol, quote.source, quote.listing, quote.generation)
            != (head.venue, head.symbol, session.source, session.mapping, session.generation)
        ):
            return "PAUSED"
        now = quote.checked_ms
    for quote in tape:
        # A snapshot observation is not an independent timestamp for either side.
        if quote.bid_ms is None or quote.ask_ms is None:
            return "UNPRICED"
        status = native.screen(
            book,
            session,
            quote.model_dump(),
            quote.checked_ms,
            cohort=cohort,
            approved=head.historically_approved,
            decision=decision,
        )
        if status == "UNPRICED":
            continue
        if status != "RECHECK":
            return status
        losses = sum(max(0, -t["realized"]) for t in book["trades"])
        debit = quote.ask + native.cost(head.venue, quote.ask, quote.ask)
        used = head.carried_loss_paise + head.extra_reserve_paise + losses
        return "RECHECK" if used + debit <= head.ceiling_paise else "COST_LIMIT"
    return "UNPRICED"


def verify_rollover(previous: CampaignHead, following: CampaignHead, *, native) -> None:
    """Require settled, independently reconciled day boundaries. Never create a new loss allowance."""
    old, new = (CampaignHead.model_validate(h) for h in (previous, following))
    left, right = (json.loads(h.book, object_pairs_hook=_unique) for h in (old, new))
    for book in (left, right):
        native.ledger.validate(book)
    losses = sum(max(0, -t["realized"]) for t in left["trades"] if t["realized"] is not None)
    if (
        not old.reconciled
        or not new.reconciled
        or old.pending_order
        or left["carry"]
        or native.ledger.reserved(left)
        or native.ledger.pending_signals(left)
        or old.halted
        and not new.halted
        or (new.historically_approved and not old.historically_approved)
        or not old.venue == new.venue == left["venue"] == right["venue"]
        or date.fromisoformat(left["day"]) >= date.fromisoformat(right["day"])
        or left["updated_ms"] > right["updated_ms"]
        or new.ceiling_paise > old.ceiling_paise
        or new.extra_reserve_paise < old.extra_reserve_paise
        or new.carried_loss_paise != old.carried_loss_paise + losses
    ):
        raise ValueError("Unverified venue rollover")


class Exposure(Record):
    reference: ID
    venue: Venue
    horizon: Literal["intraday", "swing", "ownership"]
    issuer: ID
    isin: ID
    sector: ID
    paise_including_fees: Stamp = Field(gt=0)
    pending: bool


def concentration(existing: tuple[Exposure, ...], idea: Exposure, *, issuer: int, sector: int, portfolio: int) -> str:
    """Compare one unallocated idea to the complete book. Never net listings or borrow across horizons."""
    if any(type(x) is not int or x < 0 for x in (issuer, sector, portfolio)):
        raise ValueError("Missing exposure limit")
    idea = Exposure.model_validate(idea)
    rows = tuple(Exposure.model_validate(e) for e in existing) + (idea,)
    if not idea.pending or len({r.reference for r in rows}) != len(rows):
        return "DUPLICATE"
    mapping = {}
    sectors = {}
    for row in rows:
        if (
            mapping.setdefault(row.isin, row.issuer) != row.issuer
            or sectors.setdefault(row.issuer, row.sector) != row.sector
        ):
            return "UNRESOLVED"
    if sum(r.pending and r.issuer == idea.issuer for r in rows) > 1:
        return "DUPLICATE"
    for field, limit in (("issuer", issuer), ("sector", sector), (None, portfolio)):
        amount = sum(r.paise_including_fees for r in rows if not field or getattr(r, field) == getattr(idea, field))
        if amount > limit:
            return "LIMIT"
    return "UNFUNDED"


class Holding(Record):
    as_of_ms: Stamp
    expires_ms: Stamp
    shares: Stamp
    settled: Stamp
    pledged: Stamp
    eligible: Stamp
    lot: Stamp = Field(gt=0)
    price_paise: Stamp = Field(gt=0)
    target_paise: Stamp
    fees_paise: Stamp


def partial_reduction(snapshot: Holding | None, now_ms: int, *, urgent: bool) -> tuple[int, bool]:
    """Upper bound for review, retaining the urgent warning separately even if no lot is transferable."""
    if type(urgent) is not bool:
        raise ValueError("Unknown warning state")
    if snapshot is None or type(now_ms) is not int:
        return 0, urgent
    held = Holding.model_validate(snapshot)
    if not (
        held.as_of_ms <= now_ms < held.expires_ms
        and held.pledged <= held.settled <= held.shares
        and held.eligible <= held.settled - held.pledged
    ):
        return 0, urgent
    excess = held.shares * held.price_paise - held.target_paise
    units = min(held.shares - held.lot, held.eligible, excess // held.price_paise)
    whole = max(0, units // held.lot * held.lot)
    return (whole if whole * held.price_paise > held.fees_paise else 0), urgent
