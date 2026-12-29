"""One synthetic FX session, 1,000 units per fill and one USD cent per price point."""

from collections.abc import Callable
from dataclasses import dataclass, fields
from typing import Literal

from ..clock import Access, Decision, Quote, Tick, Uncertainty
from ..opportunities import Parent

UNITS = 1_000


@dataclass(frozen=True)
class Limits:
    """Caller supplies the strictest applicable ceilings. These are offline inputs only."""
    capital_cents: int
    slots: int
    max_risk_cents: int
    loss_limit_cents: int
    drawdown_limit_cents: int
    attempts: int
    cooldown_ms: int
    fee_cents: int = 4
    slip: int = 1
    stop: int = 100
    target: int = 300
    latency_ms: int = 250

    def __post_init__(self):
        if any(type(v := getattr(self, f.name)) is not int or v < 0 for f in fields(self)):
            raise ValueError("limits require nonnegative integers")
        if min(self.capital_cents, self.stop, self.target) <= 0 or self.latency_ms >= 30_000:
            raise ValueError("invalid offline FX terms")


@dataclass(frozen=True)
class Event:
    """Fresh publication or clock boundary. Interrupted denotes known downtime, incomplete a hole."""
    instrument: str
    tick: Tick
    quote: Quote | None
    access: Access
    complete: bool = True
    interrupted: bool = False
    flatten: bool = False

    def __post_init__(self):
        if not self.instrument or any(type(v) is not bool for v in (self.complete, self.interrupted, self.flatten)):
            raise ValueError("invalid session tick")
        if self.quote and (self.interrupted or self.quote.publication.visible(self.tick) is False):
            raise ValueError("unavailable quote")


@dataclass(frozen=True)
class Check:
    """Immutable pre-commit ledger view. A hook may veto but cannot waive a mandatory limit."""
    parent: str
    stage: Literal["proposal", "recheck", "reservation", "fill"]
    tick: Tick
    revision: int
    pending: tuple[str, ...]
    opened: tuple[str, ...]
    unavailable: tuple[str, ...]
    held_cents: int
    capital_cents: int
    spread: int
    native_reason: str | None


type Review = Callable[[Parent, Event], Decision]
type Overlay = Callable[[Check], Decision]


@dataclass(frozen=True)
class Result:
    parent: str
    at_ms: int
    status: Literal["settled", "no_trade", "unknown"]
    reason: str
    net_cents: int | None
    basis: Literal["simulated", "unknown"]
    interrupted: bool = False
    requested_ms: int | None = None
    entry_ms: int | None = None
    exit_ms: int | None = None
    posted_ms: int | None = None
    entry_price: int | None = None
    exit_price: int | None = None
    gross_cents: int | None = None
    fees_cents: int | None = None


@dataclass(frozen=True)
class Posting:
    revision: int
    tick: Tick
    parent: str
    action: str
    reason: str
    quote_id: str | None
    pending: int
    opened: int
    held_cents: int
    cash_cents: int


@dataclass(frozen=True)
class Report:
    results: tuple[Result, ...]
    postings: tuple[Posting, ...]
    cash_cents: int | None
    peak_holds: int | None
    drawdown_cents: int | None
    uncertainty: Uncertainty | None
    interrupted: bool
