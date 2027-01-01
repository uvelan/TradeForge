"""Disabled rehearsal of observation, rollback, acceptance and deferred studies."""

from typing import Literal

from pydantic import Field

from research_backend.app.contracts_v2 import ID, Record, Stamp
from research_backend.app.policy_bounds.authority import Checkpoint, Qualification, Receipt, Rehearsal
from scripts.model_evaluation import Digest


class Day(Record):
    scope: Qualification
    session: ID
    at_ms: Stamp
    baseline: tuple[ID, ...]
    observed: tuple[ID, ...]
    net_minor: int | None
    cost_minor: Stamp
    shadow_allocations: Stamp
    protection_misses: Stamp
    unreconciled: Stamp


def observe(scope, calendar, days):
    scope = Qualification.model_validate(scope)
    calendar = tuple(calendar)
    days = tuple(map(Day.model_validate, days))
    if (
        scope.classification != "independent"
        or len(days) != 20
        or len(set(calendar)) != len(calendar)
        or tuple(d.session for d in days) != calendar[:20]
    ):
        raise ValueError("Expected first 20 operational sessions")
    last = scope.observation_start_ms - 1
    for day in days:
        if (
            day.scope != scope
            or day.baseline != day.observed
            or len(set(day.baseline)) != len(day.baseline)
            or not last < day.at_ms <= scope.observation_end_ms
            or day.shadow_allocations
            or day.protection_misses
            or day.unreconciled
        ):
            raise ValueError("Unmatched observation")
        last = day.at_ms
    return dict(
        market=scope.market,
        opportunities=sum(len(d.baseline) for d in days),
        missing=sum(d.net_minor is None for d in days),
        observed_net=sum(d.net_minor or 0 for d in days),
        cost=sum(d.cost_minor for d in days),
        operational=False,
    )


class Restore(Record):
    scope: Qualification
    head: Checkpoint
    policy: Digest
    exclusive: bool
    held: Stamp
    pending: Stamp
    unresolved: Stamp
    backup_quarantined: bool
    off_host_receipt: Digest
    witness: Digest
    checks: tuple[ID, ...]
    copied_credentials: bool
    schedule_rearmed: bool

    def validate_scope(self, scope, head):
        if (
            self.scope != scope
            or self.head != head
            or self.policy != scope.effective_policy
            or not self.exclusive
            or self.held
            or self.pending
            or self.unresolved
            or not self.backup_quarantined
            or self.witness != self.off_host_receipt
            or self.copied_credentials
            or self.schedule_rearmed
            or set(self.checks)
            != {"tail", "loss_locks", "continuity", "protection", "schedule_return", "rollback", "reader", "audit"}
        ):
            raise PermissionError("Rehearsal incomplete")


class Drill:
    def __init__(self, verifier, clock):
        self.rehearsal = Rehearsal(verifier, clock)

    def begin(self, scope, calendar, days, head, restored, observation: Receipt, approval: Receipt):
        observe(scope, calendar, days)
        Restore.model_validate(restored).validate_scope(scope, head)
        self.rehearsal.reserve(scope, head, observation, approval)

    def close(self, scope, head, restored, completion: Receipt):
        Restore.model_validate(restored).validate_scope(scope, head)
        self.rehearsal.finish(scope, head, completion)
        return "REHEARSAL_ONLY"


FIRST = frozenset(("I2", "S2", "L3", "L5"))
NEXT = frozenset(("I3", "I4", "I5", "S3", "S4", "S5", "L4", "L6"))


class Charter(Record):
    family: ID
    comparator: Digest
    holdout: Digest
    config: Digest
    minimum_blocks: int = Field(gt=0)
    owner: ID
    reviewer: ID
    outcome: Literal["HOLD", "REJECT", "PENDING"]


def research(charters):
    rows = tuple(map(Charter.model_validate, charters))
    families = {row.family for row in rows}
    if (
        families not in (FIRST, FIRST | NEXT)
        or len(rows) != len(families)
        or len({r.holdout for r in rows}) != len(rows)
        or any(r.reviewer == r.owner for r in rows)
    ):
        raise ValueError("Incomplete preregistration")
    if families & NEXT and (
        set(r.family for r in rows[: len(FIRST)]) != FIRST
        or any(r.outcome == "PENDING" for r in rows if r.family in FIRST)
    ):
        raise ValueError("T25 disposition required")
    return "HOLD"
