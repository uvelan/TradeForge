"""S1 studies on an isolated India tape. Eligibility and later outcome labels are separate."""

import hashlib
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..india_workspace import Bar, Listing, Positive
from ..research_agent import digest


class Rules(Record):
    minimum_peers: int = Field(ge=5)
    max_gap_bp: Stamp
    horizon: Literal["swing"] = "swing"


class Peer(Record):
    listing: Listing
    bars: tuple[Bar, ...]
    common_basis: bool


class Delivery(Record):
    issuer: ID
    close_ms: Positive
    known_ms: Stamp
    committed: Positive
    confirmed: bool


class Study(Record):
    snapshot: Snapshot
    rules: Rules
    sessions: tuple[Positive, ...] = Field(min_length=64, max_length=64)
    sector: tuple[Peer, ...]
    event_clear: bool
    confirmation: Delivery | None = None


class Signal(Record):
    issuer: ID
    state: Literal["ready", "building", "unavailable", "excluded"]
    delivery_challenger: bool | None
    sector_rank: Positive | None
    peers: Stamp
    strategy_sha256: str
    data_sha256: str
    config_sha256: str


def _median(values):
    ordered = sorted(values)
    return Fraction(ordered[9] + ordered[10], 2)


def screen(study: Study) -> Signal:
    """Rank the complete predeclared peer population before considering any breakout."""
    study = Study.model_validate(study)
    s = study.snapshot
    scope = s.scope
    if scope.horizon != "swing" or scope.venue == "FX" or sorted(set(study.sessions)) != list(study.sessions):
        raise ValueError("Expected 64 distinct ordered India sessions")
    universe = {p.listing.issuer: p for p in study.sector}
    if len(universe) != len(study.sector) or scope.subject not in universe:
        raise ValueError("Ambiguous sector population")
    chosen = universe[scope.subject]

    def result(state, rank=None, challenge=None):
        return Signal(
            issuer=scope.subject,
            state=state,
            delivery_challenger=challenge,
            sector_rank=rank,
            peers=len(universe),
            strategy_sha256=hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
            data_sha256=digest(study.model_dump(mode="json", exclude={"rules", "confirmation"})),
            config_sha256=digest(study.rules.model_dump(mode="json")),
        )

    if len(universe) < study.rules.minimum_peers:
        return result("unavailable")
    returns = {}
    for issuer, peer in universe.items():
        listing = peer.listing
        if not (
            listing.visible(s)
            and listing.sector == chosen.listing.sector
            and listing.valid_at(study.sessions[-1])
            and listing.valid_at(scope.cutoff_ms)
            and listing.status == "active"
            and listing.series == "EQ"
            and listing.membership != "outside"
            and listing.lot == 1
        ):
            return result("excluded")
        if (
            not peer.common_basis
            or tuple(b.close_ms for b in peer.bars) != study.sessions
            or any(
                not b.visible(s) or b.exchange_id != listing.exchange_id or not b.actions_verified for b in peer.bars
            )
        ):
            return result("unavailable")
        returns[issuer] = Fraction(peer.bars[-1].close, peer.bars[0].close)
    # Subtracting the same sector return preserves order. Ties at the boundary take the worst rank.
    rank = sum(value >= returns[scope.subject] for value in returns.values())
    bars = chosen.bars
    close = bars[-1].close
    prior = bars[-21:-1]
    typical = _median(b.volume for b in prior)
    ready = (
        study.event_clear
        and rank * 5 <= len(universe)
        and close > max(b.high for b in prior)
        and 50 * close > sum(b.close for b in bars[-50:])
        and typical > 0
        and bars[-1].volume * 2 >= typical * 3
    )
    delivery = study.confirmation
    proof = None
    if (
        delivery
        and delivery.issuer == scope.subject
        and delivery.close_ms == study.sessions[-1]
        and delivery.close_ms <= delivery.known_ms <= scope.cutoff_ms
        and delivery.committed <= s.position
    ):
        proof = bool(ready and delivery.confirmed)
    return result("ready" if ready else "building", rank, proof)


class Day(Record):
    open_ms: Positive
    bar: Bar


class Opening(Record):
    issuer: ID
    open_ms: Positive
    checked_ms: Positive
    ask_paise: Positive
    event_clear: bool
    verified_first: bool


class Settlement(Record):
    issuer: ID
    trigger_ms: Positive
    observed_ms: Positive
    bid_paise: Positive
    fees_paise: Stamp
    verified: bool


class Outcome(Record):
    status: Literal["no-candidate", "unavailable", "gap", "event", "open", "unpriced", "low", "timer"]
    complete_block: bool
    trigger_ms: Stamp | None = None
    net_paise: int | None = None


def evaluate(
    study: Study,
    signal: Signal,
    calendar: tuple[int, ...],
    days: tuple[Day, ...],
    opening: Opening | None,
    settlement: Settlement | None,
    *,
    challenger=False,
) -> Outcome:
    """A close trigger is not an exit price. The matched tape must include a later verified fill."""
    if screen(study) != signal or type(challenger) is not bool:
        raise ValueError("Changed strategy, data or configuration")
    if (
        len(calendar) != 20
        or any(type(t) is not int or t <= study.snapshot.scope.cutoff_ms for t in calendar)
        or sorted(set(calendar)) != list(calendar)
    ):
        raise ValueError("A predeclared 20-session block is required")
    days = tuple(Day.model_validate(d) for d in days)
    stock = next(p for p in study.sector if p.listing.issuer == signal.issuer)
    if tuple(d.open_ms for d in days) != calendar[: len(days)] or any(
        d.bar.exchange_id != stock.listing.exchange_id
        or d.bar.venue != stock.listing.venue
        or not d.bar.actions_verified
        or not d.open_ms < d.bar.close_ms
        or i < 19
        and d.bar.known_ms >= calendar[i + 1]
        for i, d in enumerate(days)
    ):
        raise ValueError("Incomplete session ordering or listing")

    def outcome(status, trigger=None, net=None):
        return Outcome(status=status, complete_block=len(days) == 20, trigger_ms=trigger, net_paise=net)

    if signal.state != "ready" or challenger and signal.delivery_challenger is not True:
        return outcome("no-candidate")
    if not opening or not days:
        return outcome("unavailable")
    opening = Opening.model_validate(opening)
    if (
        opening.issuer != signal.issuer
        or opening.open_ms != calendar[0]
        or not opening.verified_first
        or not opening.open_ms <= opening.checked_ms < days[0].bar.close_ms
        or opening.ask_paise % stock.listing.tick
    ):
        return outcome("unavailable")
    if not opening.event_clear:
        return outcome("event")
    close = stock.bars[-1].close
    if abs(opening.ask_paise - close) * 10000 > study.rules.max_gap_bp * close:
        return outcome("gap")
    previous = list(stock.bars[-10:])
    for i, d in enumerate(days, 1):
        reason = "low" if d.bar.close < min(b.low for b in previous[-10:]) else "timer" if i == 20 else None
        if reason:
            trigger = d.bar.known_ms
            if settlement:
                sale = Settlement.model_validate(settlement)
                if (
                    sale.issuer == signal.issuer
                    and sale.trigger_ms == trigger
                    and sale.verified
                    and sale.observed_ms > trigger
                    and not sale.bid_paise % stock.listing.tick
                ):
                    return outcome(reason, trigger, sale.bid_paise - opening.ask_paise - sale.fees_paise)
            return outcome("unpriced", trigger)
        previous.append(d.bar)
    return outcome("open")
