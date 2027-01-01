"""Offline SAFE4 rehearsal. No signer, dispatch, lease, allocation or ownership API.

The caller supplies an independent current scope and checkpoint, trusted time
and a purpose-specific signature verifier. A rehearsal is local to one run.
Its state must never be treated as a durable operating coordinator.
"""

import hashlib
import json
from collections.abc import Callable
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Counter = Annotated[int, Field(ge=0, lt=2**63)]
Purpose = Literal["P22", "P24", "P25", "rollback"]
Verifier = Callable[[Purpose, bytes, bytes], bool]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", revalidate_instances="always")


class Checkpoint(Record):
    sequence: Counter
    digest: Digest


class Qualification(Record):
    market: Literal["INDIA", "FX"]
    profile: UUID
    scope: UUID
    classification: Literal["independent", "coupled", "pinned_campaign"]
    build: Digest
    configuration: Digest
    effective_policy: Digest
    migration_manifest: Digest
    generation: Annotated[int, Field(gt=0, lt=2**63)]
    observation_start_ms: Counter
    observation_end_ms: Counter
    initial: Checkpoint
    closing: Checkpoint


class Link(Record):
    previous_digest: Digest
    checkpoint: Checkpoint
    reconciled: bool


class Statement(Record):
    purpose: Purpose
    qualification: Qualification
    issued_ms: Counter
    expires_ms: Counter
    prior_receipt: Digest | None
    head: Checkpoint
    path: tuple[Link, ...]
    checks: tuple[str, ...]

    def canonical(self) -> bytes:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return b"TradeForge/SAFE4/v5\0" + payload.encode()

    def digest(self) -> str:
        return hashlib.sha256(self.canonical()).hexdigest()


class Receipt(Record):
    statement: Statement
    signature: Annotated[bytes, Field(min_length=1)]


_FLAT = {
    "flat",
    "orders_drained",
    "signals_drained",
    "liabilities_priced",
    "settlements_clear",
    "reservations_clear",
    "peer_fenced",
    "sequence_reconciled",
    "exclusive_writer",
    "loss_locks_preserved",
}
_REQUIRED = {
    "P22": {"read_only", "observation_complete", "no_new_allocations"},
    "P24": _FLAT | {"explicit_approval", "schedule_return", "isolated_restore", "no_replay"},
    "P25": {
        "slo_met",
        "continuity",
        "audit_complete",
        "isolated_restore",
        "unchanged_limits",
        "historical_reader",
        "no_exceptions",
        "sequence_reconciled",
    },
    "rollback": _FLAT
    | {
        "fresh_approval",
        "proposals_disabled",
        "reverse_reconciled",
        "pins_compatible",
        "worker_compatible",
        "journal_compatible",
        "inventory_compatible",
        "schema_compatible",
        "no_dispatch",
        "no_inherited_consent",
    },
}


class Rehearsal:
    """Serialize both markets in this simulation. A refusal never clears the reservation."""

    def __init__(self, verifier: Verifier, clock_ms: Callable[[], int]):
        self._verify = verifier
        self._clock = clock_ms
        self._lock = Lock()
        self._pending: Statement | None = None
        self._opened_ms = 0
        self._spent: dict[tuple[str, UUID, UUID], int] = {}

    @property
    def pending(self) -> bool:
        return self._pending is not None

    def _check(
        self, receipt: Receipt, allowed: tuple[Purpose, ...], scope: Qualification, previous: Statement | None
    ) -> Statement:
        signed = Receipt.model_validate(receipt)
        item = signed.statement
        if (
            item.purpose not in allowed
            or item.qualification != scope
            or scope.classification != "independent"
            or scope.observation_start_ms >= scope.observation_end_ms
            or scope.initial.sequence > scope.closing.sequence
            or (scope.initial.sequence == scope.closing.sequence and scope.initial != scope.closing)
            or item.issued_ms < scope.observation_end_ms
            or item.prior_receipt != (previous.digest() if previous else None)
            or (previous is not None and item.issued_ms <= previous.issued_ms)
            or (previous is None and item.path)
            or len(item.checks) != len(_REQUIRED[item.purpose])
            or set(item.checks) != _REQUIRED[item.purpose]
            or self._verify(item.purpose, item.canonical(), signed.signature) is not True
        ):
            raise PermissionError("Missing or mismatched signed evidence")
        head = previous.head if previous else scope.closing
        for link in item.path:
            if (
                not link.reconciled
                or link.previous_digest != head.digest
                or link.checkpoint.sequence != head.sequence + 1
            ):
                raise PermissionError("Unreconciled checkpoint path")
            head = link.checkpoint
        if head != item.head:
            raise PermissionError("Missing checkpoint path")
        return item

    def _current(self, *items: Statement):
        now = self._clock()
        if type(now) is not int or any(not item.issued_ms <= now < item.expires_ms for item in items):
            raise PermissionError("Receipt not current")
        return now

    def reserve(self, scope: Qualification, head: Checkpoint, observation: Receipt, approval: Receipt) -> None:
        with self._lock:
            if self.pending:
                raise PermissionError("Transition already pending")
            scope = Qualification.model_validate(scope)
            observed = self._check(observation, ("P22",), scope, None)
            requested = self._check(approval, ("P24",), scope, observed)
            key = (scope.market, scope.profile, scope.scope)
            if requested.head != Checkpoint.model_validate(head) or scope.generation <= self._spent.get(key, 0):
                raise PermissionError("Stale or repeated transition")
            self._opened_ms = self._current(observed, requested)
            self._spent[key] = scope.generation
            self._pending = requested

    def finish(self, scope: Qualification, head: Checkpoint, completion: Receipt) -> None:
        with self._lock:
            if self._pending is None or self._pending.qualification != Qualification.model_validate(scope):
                raise PermissionError("No matching reservation")
            final = self._check(completion, ("P25", "rollback"), self._pending.qualification, self._pending)
            if final.issued_ms <= self._opened_ms or final.head != Checkpoint.model_validate(head):
                raise PermissionError("Wrong closing checkpoint")
            self._current(final)
            self._pending = None
