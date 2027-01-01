"""Immutable India daily observations in UTC milliseconds and integer paise."""

from fractions import Fraction
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Record, Snapshot, Stamp

Venue = Literal["NSE", "BSE"]
Positive = Annotated[int, Field(gt=0, lt=2**63)]

# Ordered historical control from scripts.india_upstox.LISTINGS, never a current universe.
CONTROL = (
    ("BHARTIARTL", "INE397D01024"),
    ("HDFCBANK", "INE040A01034"),
    ("ICICIBANK", "INE090A01021"),
    ("INFY", "INE009A01021"),
    ("ITC", "INE154A01025"),
    ("LT", "INE018A01030"),
    ("MARUTI", "INE585B01010"),
    ("RELIANCE", "INE002A01018"),
    ("SBIN", "INE062A01020"),
    ("TCS", "INE467B01029"),
)


class Dated(Record):
    venue: Venue
    source: ID
    known_ms: Stamp
    committed: Positive

    def visible(self, snap: Snapshot):
        return (
            self.venue == snap.scope.venue and self.known_ms <= snap.scope.cutoff_ms and self.committed <= snap.position
        )


class Listing(Dated):
    issuer: ID
    isin: ID
    symbol: ID
    exchange_id: ID
    series: ID
    sector: ID
    starts_ms: Stamp
    ends_ms: Stamp
    status: Literal["active", "suspended", "delisted"]
    membership: Literal["control", "N200", "N500", "BSE-native", "BSE-mapped", "outside"]
    tick: Positive
    lot: Positive

    @model_validator(mode="after")
    def valid(self):
        if (
            self.starts_ms >= self.ends_ms
            or (self.membership == "control" and (self.symbol, self.isin) not in CONTROL)
            or (self.membership.startswith("BSE-") and self.venue != "BSE")
            or (self.membership in ("N200", "N500") and self.venue != "NSE")
        ):
            raise ValueError("Unverified dated membership")
        return self

    def valid_at(self, at_ms):
        return self.starts_ms <= at_ms < self.ends_ms


class Session(Dated):
    close_ms: Positive
    trading: bool


class Bar(Dated):
    exchange_id: ID
    close_ms: Positive
    opening: Positive
    high: Positive
    low: Positive
    close: Positive
    volume: Stamp
    fees_paise: Stamp
    tariff: ID
    actions_verified: bool

    @model_validator(mode="after")
    def valid(self):
        if not (
            self.low <= min(self.opening, self.close) <= max(self.opening, self.close) <= self.high
            and self.known_ms >= self.close_ms
        ):
            raise ValueError("Unverified daily row")
        return self


class Action(Dated):
    issuer: ID
    event: ID
    effective_ms: Positive
    before: Positive
    after: Positive


class Chain(Record):
    listing: Listing | None
    rows: tuple[Bar, ...]
    adjusted: tuple[tuple[int, int], ...]
    missing: tuple[Stamp, ...]
    status: Literal["ready", "unresolved", "excluded", "incomplete"]


def chain(
    snap: Snapshot,
    listings: tuple[Listing, ...],
    calendar: tuple[Session, ...],
    bars: tuple[Bar, ...],
    actions: tuple[Action, ...],
) -> Chain:
    """Preserve raw bars. Adjust only for effective and already known splits, without rounding."""
    snap = Snapshot.model_validate(snap)
    cutoff = snap.scope.cutoff_ms
    if snap.scope.venue == "FX":
        raise ValueError("Expected India")
    names = [r for r in listings if r.visible(snap) and r.issuer == snap.scope.subject]
    current = [r for r in names if r.valid_at(cutoff)]
    if len(current) != 1:
        return Chain(listing=None, rows=(), adjusted=(), missing=(), status="unresolved")
    listing = current[0]
    days = {}
    for day in calendar:
        if day.visible(snap) and day.close_ms <= cutoff:
            if day.close_ms in days:
                raise ValueError("Ambiguous venue calendar")
            days[day.close_ms] = day.trading
    dates = sorted(t for t in days if days[t])[-20:]
    factors = {}
    for a in actions:
        if a.visible(snap) and a.issuer == listing.issuer and a.effective_ms <= cutoff:
            if factors.setdefault(a.event, a) != a:
                raise ValueError("Disputed corporate action")
    rows, adjusted, missing = [], [], []
    for date in dates:
        ids = [r for r in names if r.valid_at(date)]
        matches = [
            b
            for b in bars
            if b.visible(snap) and b.close_ms == date and len(ids) == 1 and b.exchange_id == ids[0].exchange_id
        ]
        if (
            len(matches) != 1
            or not matches[0].actions_verified
            or ids[0].status != "active"
            or any(p % ids[0].tick for p in (matches[0].opening, matches[0].high, matches[0].low, matches[0].close))
        ):
            missing.append(date)
            continue
        bar = matches[0]
        price = Fraction(bar.close)
        for action in factors.values():
            if date < action.effective_ms:
                price *= Fraction(action.before, action.after)
        rows.append(bar)
        adjusted.append((price.numerator, price.denominator))
    status = "ready"
    if listing.status != "active" or listing.series != "EQ" or listing.lot != 1 or listing.membership == "outside":
        status = "excluded"
    elif len(rows) != 20:
        status = "incomplete"
    return Chain(listing=listing, rows=tuple(rows), adjusted=tuple(adjusted), missing=tuple(missing), status=status)
