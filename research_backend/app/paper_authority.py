"""Scoped checks for an already-owned paper writer. No I/O or automatic grant renewal.

The writer supplies a fresh authenticated State at each check, under its native
commit lock. This module never consumes inventory. The native ledger enforces
exactly-once effects and verifies executable quotes before each reduction.
"""

from collections.abc import Callable
from dataclasses import dataclass
from threading import RLock

ACTIONS = ("OBSERVE", "INCREASE", "CANCEL", "REDUCE")


def _number(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**53


def _label(value: object) -> bool:
    return type(value) is str and bool(value.strip())


@dataclass(frozen=True, slots=True)
class Grant:
    action: str
    revision: int
    effective_ms: int
    expiry_ms: int
    revoked: bool = False

    def __post_init__(self):
        if (self.action not in ACTIONS or not all(map(_number, (self.revision, self.effective_ms, self.expiry_ms)))
                or self.effective_ms >= self.expiry_ms or type(self.revoked) is not bool):
            raise ValueError("invalid paper grant")


@dataclass(frozen=True, slots=True)
class Obligation:
    instrument: str
    reservation: str
    pending: int
    remaining: int

    def __post_init__(self):
        if not (_label(self.instrument) and _label(self.reservation) and _number(self.pending) and _number(self.remaining)):
            raise ValueError("invalid paper obligation")


@dataclass(frozen=True, slots=True)
class State:
    pool: str
    session: str
    policy: str
    source: str
    generation: int
    instruments: tuple[str, ...]
    grants: tuple[Grant, ...]
    inventory: tuple[Obligation, ...]
    health_ms: int | None = None
    trusted: bool = False
    reconciled: bool = True
    stopped: bool = False
    first_loss_ms: int | None = None

    def __post_init__(self):
        if (not all(map(_label, (self.pool, self.session, self.policy, self.source))) or not _number(self.generation)
                or not all(type(v) is tuple for v in (self.instruments, self.grants, self.inventory))
                or not all(map(_label, self.instruments)) or len(set(self.instruments)) != len(self.instruments)
                or not all(type(g) is Grant for g in self.grants)
                or len({g.action for g in self.grants}) != len(self.grants)
                or not all(type(i) is Obligation and i.instrument in self.instruments for i in self.inventory)
                or len({i.reservation for i in self.inventory}) != len(self.inventory)
                or any(type(v) is not bool for v in (self.trusted, self.reconciled, self.stopped))
                or any(v is not None and not _number(v) for v in (self.health_ms, self.first_loss_ms))):
            raise ValueError("invalid authority state")

    def grant(self, action: str) -> Grant | None:
        return next((g for g in self.grants if g.action == action), None)

    def find(self, reservation: str | None) -> Obligation | None:
        return next((i for i in self.inventory if i.reservation == reservation), None)


@dataclass(frozen=True, slots=True)
class Receipt:
    at_ms: int | None
    action: str
    generation: int
    revision: int | None
    reason: str | None
    pending: int
    remaining: int
    first_loss_ms: int | None


@dataclass(frozen=True, slots=True)
class Ticket:
    instrument: str
    generation: int
    issued_ms: int
    revision: int


class Guard:
    """Bind one pool and generation. A successor needs a fresh guard after reconciliation."""

    def __init__(self, pinned: State, latest: Callable[[], State], clock: Callable[[], int], *,
                 protection_only: bool = True, alert: Callable[[Receipt], None] | None = None):
        if type(pinned) is not State or type(protection_only) is not bool:
            raise ValueError("invalid guard binding")
        self._pin, self._latest, self._clock = pinned, latest, clock
        self._alert = alert
        self._lock = RLock()
        self._receipts: list[Receipt] = []
        self._blocked = protection_only or pinned.stopped
        self._fenced = not pinned.reconciled
        self._lost = pinned.first_loss_ms
        self._boundary = self._lost
        self._revoked: set[str] = set()
        self._last = -1
        self._tickets: dict[str, Ticket] = {}
        self._retries = 0
        self._next_retry = 0

    @property
    def binding(self) -> State:
        """Immutable opening scope for native session and source checks."""
        return self._pin

    @property
    def loss_ms(self) -> int | None:
        """Loss boundary latched by the most recent authenticated checks."""
        with self._lock:
            return self._boundary

    @property
    def receipts(self) -> tuple[Receipt, ...]:
        with self._lock:
            return tuple(self._receipts)

    def _permission(self, state: State, action: str) -> str | None:
        grant = state.grant(action)
        if action in self._revoked or not grant or grant.revoked or grant != self._pin.grant(action):
            return "GRANT_REVOKED"
        if not grant.effective_ms <= self._last < grant.expiry_ms:
            return "GRANT_TIME"
        return None

    def _read(self) -> tuple[State, int]:
        current = self._latest()
        now = self._clock()
        if type(current) is not State or not _number(now):
            raise ValueError("missing authority or clock")
        if now < self._last:
            self._fenced = True
        self._last = now
        return current, now

    def _owner(self, state: State) -> str | None:
        pin = self._pin
        if self._fenced or state.generation != pin.generation or not state.reconciled:
            self._fenced = True
            return "OWNER_FENCED"
        if (state.pool, state.session, state.policy, state.source) != (pin.pool, pin.session, pin.policy, pin.source):
            self._fenced = True
            return "BINDING_CHANGED"
        self._blocked |= state.stopped
        if state.first_loss_ms is not None:
            # Keep the first incident for escalation. A later gap fences earlier quotes too.
            self._lost = state.first_loss_ms if self._lost is None else min(self._lost, state.first_loss_ms)
            self._boundary = max(self._boundary or 0, state.first_loss_ms)
        for grant in state.grants:
            if grant.revoked or grant != pin.grant(grant.action):
                self._revoked.add(grant.action)
        self._revoked.update(g.action for g in pin.grants if not state.grant(g.action))
        return None

    def checkpoint_time(self, inventory: tuple[Obligation, ...]) -> int | None:
        """Return the trusted clock only for the authenticated ledger under its commit lock."""
        with self._lock:
            try:
                state, now = self._read()
                if (self._owner(state) is None and state.trusted
                        and state.inventory == self._pin.inventory == inventory):
                    return now
            except Exception:
                return None
            return None

    def owner_valid(self) -> bool:
        """Check writer identity only. This never authorizes a read or economic effect."""
        with self._lock:
            try:
                state, _ = self._read()
                return self._owner(state) is None
            except Exception:
                return False

    def _check(self, state: State, action: str, pool: str, instrument: str,
               reservation: str | None, quantity: int) -> str | None:
        pin = self._pin
        if (action not in ACTIONS or pool != pin.pool or instrument not in pin.instruments
                or instrument not in state.instruments or not _number(quantity)):
            return "OUT_OF_SCOPE"
        if reason := self._permission(state, action):
            return reason
        if action == "OBSERVE":
            return None if reservation is None and quantity == 0 else "OUT_OF_SCOPE"
        if action == "INCREASE":
            if self._blocked or self._lost is not None:
                return "INCREASE_FENCED"
            if self._permission(state, "OBSERVE"):
                return "OBSERVATION_REQUIRED"
            if self._permission(state, "REDUCE"):
                return "PROTECTION_REQUIRED"
            if not state.trusted or state.health_ms is None or not 0 <= self._last - state.health_ms < 5000:
                return "OBSERVER_UNHEALTHY"
            if reservation is None:
                return None  # Proposal uses zero, reservation uses the requested quantity.
        opening, current = pin.find(reservation), state.find(reservation)
        if (not opening or not current or opening.instrument != instrument or current.instrument != instrument
                or current.pending > opening.pending or current.remaining > opening.remaining or not quantity):
            return "INVENTORY_MISMATCH"
        if action == "CANCEL":
            return None if quantity == current.pending else "CANCEL_QUANTITY"
        limit = current.remaining if action == "REDUCE" else current.pending
        return None if quantity <= limit else "QUANTITY_EXCEEDED"

    def __call__(self, action: str, pool: str, instrument: str,
                 reservation: str | None, quantity: int) -> str | None:
        return self._authorize(action, pool, instrument, reservation, quantity, None)

    def authorize_quote(self, action: str, pool: str, instrument: str, reservation: str | None,
                        quantity: int, observed_ms: int, received_ms: int, max_age_ms: int) -> str | None:
        """Revalidate a source-bound quote and the economic scope against a single fresh snapshot."""
        return self._authorize(action, pool, instrument, reservation, quantity, (observed_ms, received_ms, max_age_ms))

    def authorize_checkpoint(self, action: str, pool: str, instrument: str, reservation: str | None,
                             quantity: int, at_ms: int, quote: tuple[int, int, int] | None = None) -> str | None:
        """Recheck pinned inventory, clock, grants and pricing on the same final read."""
        if not _number(at_ms) or (action in ("INCREASE", "REDUCE") and quote is None):
            return "INVALID_CHECKPOINT"
        return self._authorize(action, pool, instrument, reservation, quantity, quote, checkpoint_ms=at_ms)

    def _quote(self, state: State, action: str, observed: int, received: int, age: int) -> str | None:
        if action not in ("INCREASE", "REDUCE"):
            return "OUT_OF_SCOPE"
        consent = state.grant("OBSERVE")
        if not consent or self._permission(state, "OBSERVE"):
            return "OBSERVATION_REQUIRED"
        if not all(map(_number, (observed, received, age))) or not observed <= received <= self._last:
            return "INVALID_QUOTE_CLOCK"
        if received < consent.effective_ms:
            return "OBSERVATION_REQUIRED"
        if self._boundary is not None and observed <= self._boundary:
            return "PRE_LOSS_QUOTE"
        if self._last - observed > age:
            return "STALE_QUOTE"
        return None

    def _authorize(self, action: str, pool: str, instrument: str, reservation: str | None,
                   quantity: int, quote: tuple[int, int, int] | None, *, checkpoint_ms: int | None = None) -> str | None:
        with self._lock:
            state = self._pin
            at = None
            try:
                state, at = self._read()
                reason = self._owner(state)
                if checkpoint_ms is not None and (at != checkpoint_ms or not state.trusted
                                                   or state.inventory != self._pin.inventory):
                    reason = reason or "owner unavailable"
                reason = reason or self._check(state, action, pool, instrument, reservation, quantity)
                if (not reason and checkpoint_ms is not None and action == "INCREASE"
                        and reservation is None and self._permission(state, "CANCEL")):
                    reason = "CANCELLATION_REQUIRED"
                if reason is None and quote is not None:
                    reason = self._quote(state, action, *quote)
            except Exception:
                # No source exceptions or provider details cross the receipt boundary.
                reason = "AUTHORITY_UNAVAILABLE"
            safe_action = action if action in ACTIONS else "INVALID"
            grant = state.grant(safe_action)
            receipt = Receipt(at, safe_action, self._pin.generation, grant.revision if grant else None, reason,
                              sum(i.pending for i in state.inventory), sum(i.remaining for i in state.inventory),
                              self._lost)
            self._receipts.append(receipt)
            if reason and self._alert:
                self._alert(receipt)
            return reason

    def start_read(self, instrument: str, source: str, *, reconnect: bool = False) -> Ticket | None:
        """One outstanding read per instrument. Up to five reconnects across the binding."""
        with self._lock:
            if source != self._pin.source or self("OBSERVE", self._pin.pool, instrument, None, 0):
                return None
            if reconnect:
                if self._boundary is None or self._retries >= 5 or self._last < max(self._boundary, self._next_retry):
                    return None
                self._next_retry = self._last + 250 * 2**self._retries
                self._retries += 1
            elif instrument in self._tickets:
                return None
            grant = self._pin.grant("OBSERVE")
            assert grant is not None
            ticket = Ticket(instrument, self._pin.generation, self._last, grant.revision)
            self._tickets[instrument] = ticket
            return ticket

    def accept(self, ticket: Ticket, source: str) -> bool:
        """Consume a response once, with fresh consent and owner checks."""
        with self._lock:
            if self._tickets.get(ticket.instrument) is not ticket:
                return False
            del self._tickets[ticket.instrument]
            if source != self._pin.source or self("OBSERVE", self._pin.pool, ticket.instrument, None, 0):
                return False
            return self._boundary is None or ticket.issued_ms >= self._boundary
