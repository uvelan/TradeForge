"""Offline conservation proofs. This package cannot allocate, start or submit."""

from collections.abc import Iterable
from typing import Literal

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Record, Stamp


class Slice(Record):
    owner: ID
    outstanding: tuple[tuple[ID, Stamp], ...]
    uncommitted: Stamp
    priced: bool
    frozen: bool
    unlock_ms: Stamp

    @model_validator(mode="after")
    def unique(self):
        if len(dict(self.outstanding)) != len(self.outstanding) or any(not amount for _, amount in self.outstanding):
            raise ValueError("Ambiguous liability")
        return self


class Boundary(Record):
    """A single resource in native units. Usage includes the incumbent and every pending debit."""

    budget: ID
    unit: ID
    maximum: Stamp
    consumed: Stamp
    reset_ms: Stamp
    slices: tuple[Slice, ...] = Field(min_length=1)
    slots: tuple[tuple[Stamp, ID], ...] = ()

    @model_validator(mode="after")
    def conserved(self):
        owners = {s.owner for s in self.slices}
        if len(owners) != len(self.slices):
            raise ValueError("Repeated owner")
        assigned = [ref for s in self.slices for ref, _ in s.outstanding]
        if len(set(assigned)) != len(assigned):
            raise ValueError("Duplicate reservation or fill")
        if self.unit == "slots":
            if self.maximum > 4 or self.consumed or len(self.slots) != len(dict(self.slots)):
                raise ValueError("Invalid legacy capacity")
            if any(owner not in owners or slot >= self.maximum for slot, owner in self.slots):
                raise ValueError("Unowned slot")
            for part in self.slices:
                if any(amount != 1 for _, amount in part.outstanding) or len(
                    part.outstanding
                ) + part.uncommitted != sum(owner == part.owner for _, owner in self.slots):
                    raise ValueError("Slot allocation mismatch")
        elif self.slots:
            raise ValueError("Slots are a separate resource")
        if self.available < 0:
            raise ValueError("Overallocated parent allowance")
        return self

    @property
    def available(self):
        return self.maximum - self.consumed - sum(s.uncommitted + sum(q for _, q in s.outstanding) for s in self.slices)


class Checkpoint(Record):
    profile: ID
    policy: str = Field(pattern=r"^[a-f0-9]{64}$")
    owner_generation: Stamp = Field(gt=0)
    sequence: Stamp
    observed_ms: Stamp
    stopped: bool
    emergency: bool
    limits: tuple[Boundary, ...] = Field(min_length=1)
    protection_owner: ID
    protection_due_ms: Stamp

    @model_validator(mode="after")
    def unique(self):
        if len({b.budget for b in self.limits}) != len(self.limits):
            raise ValueError("Multiple copies of the same parent")
        return self


def compare(reference: Checkpoint, proposed: Checkpoint) -> None:
    """Reject any effective change, including a tighter rule that could suppress protection."""
    reference = Checkpoint.model_validate(reference)
    proposed = Checkpoint.model_validate(proposed)
    if reference != proposed:
        raise ValueError("Policy, ownership, headroom or protection drift")


def replay(pairs: Iterable[tuple[Checkpoint, Checkpoint]]) -> int:
    """Compare complete ordered streams, including retries and restarts. No implicit rollover."""
    previous = None
    count = 0
    for old, new in pairs:
        compare(old, new)
        if previous is not None:
            if (old.profile, old.policy, old.owner_generation, old.protection_owner) != (
                previous.profile,
                previous.policy,
                previous.owner_generation,
                previous.protection_owner,
            ):
                raise ValueError("Unexpected scope or owner change")
            if old != previous:
                if old.sequence != previous.sequence + 1 or old.observed_ms < previous.observed_ms:
                    raise ValueError("Missing or reordered checkpoint")
                if previous.emergency and not old.emergency or previous.stopped and not old.stopped:
                    raise ValueError("No implicit resume")
                if len(old.limits) != len(previous.limits):
                    raise ValueError("Missing resource")
                for a, b in zip(previous.limits, old.limits, strict=True):
                    if (a.budget, a.unit, a.maximum, a.slots, tuple(x.owner for x in a.slices)) != (
                        b.budget,
                        b.unit,
                        b.maximum,
                        b.slots,
                        tuple(x.owner for x in b.slices),
                    ):
                        raise ValueError("Budget changed across restart")
                    if a.reset_ms != b.reset_ms or b.consumed < a.consumed:
                        raise ValueError("Reset requires a new verified window")
                    for before, after in zip(a.slices, b.slices, strict=True):
                        if after.unlock_ms < before.unlock_ms or (before.frozen and not after.frozen):
                            raise ValueError("Earlier unlock")
                        if (
                            previous.stopped
                            or previous.emergency
                            or before.frozen
                            or not before.priced
                            or old.observed_ms < before.unlock_ms
                        ):
                            committed = dict(before.outstanding)
                            if any(q > committed.get(key, 0) for key, q in after.outstanding):
                                raise ValueError("Frozen capacity cannot accept incremental exposure")
                        if after.uncommitted + sum(dict(after.outstanding).values()) > before.uncommitted + sum(
                            dict(before.outstanding).values()
                        ):
                            raise ValueError("No headroom transfer between owners")
        previous = old
        count += 1
    if not count:
        raise ValueError("Missing reference stream")
    return count


class Review(Record):
    native_verdict: Literal["accepted", "blocked", "unknown"]
    reviewed_ms: Stamp
    signal_ms: Stamp
    quote_ms: Stamp
    valid_through_ms: Stamp
    mandatory_vote: Literal["accepted", "blocked", "missing"]
    cost_complete: bool
    conversion_fresh: bool


def fx_review(value: Review) -> Literal["matches", "hold"]:
    """Check the prior decision window for research. A match confers no execution authority."""
    v = Review.model_validate(value)
    if (
        v.native_verdict != "accepted"
        or v.mandatory_vote != "accepted"
        or not v.cost_complete
        or not v.conversion_fresh
        or not v.signal_ms <= v.quote_ms <= v.reviewed_ms <= v.valid_through_ms
        or v.reviewed_ms >= v.signal_ms + 60_000
    ):
        return "hold"
    return "matches"


def check_native(reference, copy, conversion, timestamp):
    """Re-run native FIFO, FX conversion and fee arithmetic without writing the account."""
    from copy import deepcopy

    from tradeforge.storage_profiles import canonical

    from ..paper_budget import Account, revalue

    if canonical(reference) != canonical(copy):
        raise ValueError("Native ledger or effective risk policy changed")
    state = deepcopy(copy)
    Account.model_validate(state["account"])
    revalue(state, conversion, timestamp, increasing=True)
    for field in ("capital_held", "risk_held"):
        if field in reference and reference[field] != state[field]:
            raise ValueError("Native commitment discrepancy")
    return state["capital_held"], state["risk_held"]
