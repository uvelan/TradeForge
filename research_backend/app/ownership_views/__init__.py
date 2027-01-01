"""Issuer-level ownership review. All queues are unallocated, including Buy and Add."""

import hashlib
import json
from typing import Literal

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Case, CaseKey, Record, Snapshot, Stamp
from ..india33.ownership_facts import Firm, rank
from ..india_news.read import NewsView
from ..india_workspace import Positive, Venue
from ..policy_bounds.india import Holding, partial_reduction
from ..review_v2 import Decision, bindings

Queue = Literal["buy", "add", "partial-sell", "sell", "research", "hold", "review-required"]


class Factor(Record):
    issuer: ID
    cutoff_ms: Stamp
    quality: float | None = Field(ge=0, le=1)
    value: float | None = Field(ge=0, le=1)
    score: float | None = Field(ge=0, le=1)
    reason: str
    veto: bool


def factors(firms: tuple[Firm, ...], cutoff_ms: int) -> tuple[Factor, ...]:
    """Use the complete incumbent quality and valuation population once per issuer."""
    if len({f.key for f in firms}) != len(firms) or len({f.issuer for f in firms}) != len(firms):
        raise ValueError("Duplicate issuer")
    return tuple(
        Factor(
            issuer=row["issuer"],
            cutoff_ms=cutoff_ms,
            quality=row["quality"],
            value=row["value"],
            score=row["score"],
            reason=row["reason"],
            veto=row["veto"],
        )
        for row in rank(firms, cutoff_ms)
    )


class Thesis(Record):
    issuer: ID
    summary: str = Field(min_length=1, max_length=500)
    contrary: str = Field(min_length=1, max_length=500)
    indicators: tuple[ID, ...] = Field(min_length=3, max_length=5)
    low_paise: Positive
    high_paise: Positive
    known_ms: Stamp
    expires_ms: Stamp
    next_review_ms: Stamp
    invalidation: str = Field(min_length=1, max_length=300)
    governance: Literal["clear", "concern", "unknown"]
    broken: bool

    @model_validator(mode="after")
    def valid(self):
        if self.low_paise > self.high_paise or len(set(self.indicators)) != len(self.indicators):
            raise ValueError("Invalid valuation or indicators")
        return self


class Inventory(Record):
    """One reconciled economic holding. Alternative listings never multiply shares."""

    portfolio: ID
    issuer: ID
    isin: ID
    venues: tuple[Venue, ...] = Field(min_length=1, max_length=2)
    holding: Holding
    cost_basis_paise: Stamp | None


class Journal(Record):
    portfolio: ID
    case_id: ID
    version: Positive
    review_version: Positive
    actor: ID
    decision: Decision
    recorded_ms: Stamp


class Panel(Record):
    case: Case
    queue: Queue
    issuer: ID
    vector: str
    shares: Stamp | None
    review_quantity: Stamp
    urgent: bool
    allocation_paise: Literal[0] = 0
    allocation_reason: str
    factor: Factor
    thesis: Thesis
    history: tuple[Journal, ...]


def panel(
    view: NewsView,
    key: CaseKey,
    factor: Factor,
    thesis: Thesis,
    inventory: Inventory | None,
    history: tuple[Journal, ...],
    *,
    now_ms: int,
) -> Panel:
    view = NewsView.model_validate(view)
    key = CaseKey.model_validate(key)
    factor = Factor.model_validate(factor)
    thesis = Thesis.model_validate(thesis)
    history = tuple(Journal.model_validate(h) for h in history)
    snap = view.evidence.snapshot
    scope = snap.scope
    if (
        scope.horizon != "ownership"
        or scope.venue == "FX"
        or not factor.issuer == thesis.issuer == scope.subject
        or factor.cutoff_ms != scope.cutoff_ms
        or thesis.known_ms > scope.cutoff_ms
        or type(now_ms) is not int
        or not scope.cutoff_ms <= now_ms < min(snap.expires_ms, view.window.expires_ms)
    ):
        raise PermissionError("Refresh ownership evidence")
    if len(history) != key.review_version or any(
        (h.portfolio, h.case_id, h.version, h.review_version) != (key.portfolio, key.case_id, key.version, i)
        or h.recorded_ms > now_ms
        for i, h in enumerate(history, 1)
    ):
        raise ValueError("Stale journal history")
    held = None
    if inventory is not None:
        inventory = Inventory.model_validate(inventory)
        held = inventory.holding
        if (
            inventory.portfolio != key.portfolio
            or inventory.issuer != scope.subject
            or scope.venue not in inventory.venues
            or len(set(inventory.venues)) != len(inventory.venues)
            or held.as_of_ms > scope.cutoff_ms
        ):
            raise ValueError("Foreign or late inventory")

    warning = thesis.broken or thesis.governance == "concern" or factor.veto
    quantity = 0
    reason = "manual-only"
    if (
        held is None
        or held.expires_ms <= now_ms
        or (held.shares and inventory.cost_basis_paise is None)
        or not held.pledged <= held.settled <= held.shares
        or held.eligible > held.settled - held.pledged
    ):
        queue, reason = "review-required", "inventory"
    elif (
        now_ms >= min(thesis.expires_ms, thesis.next_review_ms)
        or thesis.governance == "unknown"
        or view.conflicts
        or view.retractions
        or view.evidence.omissions
        or any(c.state not in ("complete", "verified_empty") for c in view.evidence.coverage)
    ):
        queue, reason = "review-required", "evidence"
    elif warning:
        queue, reason = ("sell" if held.shares else "review-required"), "thesis-risk"
        if (
            held.shares == held.eligible
            and held.shares % held.lot == 0
            and held.shares * held.price_paise > held.fees_paise
        ):
            quantity = held.shares
    elif None in (factor.score, factor.quality, factor.value):
        queue, reason = ("review-required" if held.shares else "research"), "quality-history"
    elif held.shares and held.shares * held.price_paise > held.target_paise:
        quantity, _ = partial_reduction(held, now_ms, urgent=False)
        queue, reason = ("partial-sell" if quantity else "review-required"), "target"
    elif (
        factor.score >= 0.8
        and held.price_paise <= thesis.low_paise
        and (held.shares + held.lot) * held.price_paise + held.fees_paise <= held.target_paise
    ):
        queue, reason = ("add" if held.shares else "buy"), "unfunded"
    else:
        queue, reason = ("hold" if held.shares else "research"), "valuation"

    inputs = [r.model_dump(mode="json") if r else None for r in (factor, thesis, inventory, view.window)]
    inputs.extend(p.model_dump(mode="json") for p in view.proofs)
    fingerprint = hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    # Already lapsed estimates only support review. Bound the resulting decision by remaining live inputs.
    deadlines = [snap.expires_ms, view.window.expires_ms, thesis.expires_ms, thesis.next_review_ms]
    if held:
        deadlines.append(held.expires_ms)
    expires = min(at for at in deadlines if at > now_ms)
    case = Case(
        **key.model_dump(),
        **view.evidence.model_dump(exclude={"snapshot"}),
        snapshot=snap.model_copy(update={"expires_ms": expires}),
        available_ms=scope.cutoff_ms,
        committed=snap.position,
        decision=queue,
        changed=(),
        missing=(reason,) if queue == "review-required" else (),
        reasons=(reason, fingerprint),
    )
    return Panel(
        case=case,
        queue=queue,
        issuer=scope.subject,
        vector=bindings(case)[1],
        shares=held.shares if held else None,
        review_quantity=quantity,
        urgent=warning,
        allocation_reason=reason,
        factor=factor,
        thesis=thesis,
        history=history,
    )


class Selection(Record):
    """One tab's current request. Every switch, including a return, replaces the previous generation."""

    generation: Positive
    snapshot: Snapshot
    key: CaseKey

    def accepts(self, generation: int, panel: Panel, *, now_ms: int) -> bool:
        case = panel.case
        return (
            type(generation) is int
            and generation == self.generation
            and type(now_ms) is int
            and self.snapshot.scope.cutoff_ms <= now_ms < case.snapshot.expires_ms <= self.snapshot.expires_ms
            and self.snapshot.model_copy(update={"expires_ms": case.snapshot.expires_ms}) == case.snapshot
            and all(getattr(case, k) == getattr(self.key, k) for k in CaseKey.model_fields)
            and panel.vector == bindings(case)[1]
        )
