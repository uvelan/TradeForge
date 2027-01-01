"""Check coupled receipts offline. Preserve original single-owner routes on every failure."""

from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Record, Stamp
from ..policy_bounds import Boundary


class Pool(Record):
    name: ID
    owner: Literal["legacy"]
    pending: tuple[ID, ...]
    held: tuple[ID, ...]
    retests: tuple[ID, ...]
    emergency: tuple[ID, ...]
    limit: Boundary


class Cut(Record):
    transaction: ID
    revision: Stamp
    generation: Stamp
    committed: bool
    pools: tuple[Pool, ...] = Field(min_length=1)


def verify(before: Cut, after: Cut, action: Literal["PAUSE", "EMERGENCY"]) -> None:
    """A latch is evidence of intent only. A fill needs a separate priced receipt."""
    before, after = Cut.model_validate(before), Cut.model_validate(after)
    if (
        action not in ("PAUSE", "EMERGENCY")
        or not before.committed
        or not after.committed
        or before.transaction == after.transaction
        or before.generation != after.generation
        or after.revision != before.revision + 1
        or len(before.pools) != len(after.pools)
    ):
        raise ValueError("No single committed transition")
    for cut in before, after:
        names = [p.name for p in cut.pools]
        budgets = [p.limit.budget for p in cut.pools]
        ids = [r for p in cut.pools for r in (*p.pending, *p.held)]
        if any(len(set(keys)) != len(keys) for keys in (names, budgets, ids)):
            raise ValueError("Duplicate capacity")
        for p in cut.pools:
            if (
                len(p.limit.slices) != 1
                or p.limit.slices[0].owner != "legacy"
                or set(dict(p.limit.slices[0].outstanding)) != set(p.held + p.pending)
                or set(p.emergency) - set(p.held)
                or len(set(p.emergency)) != len(p.emergency)
            ):
                raise ValueError("Unknown authority")
    for a, b in zip(before.pools, after.pools, strict=True):
        part = a.limit.slices[0]
        retained = tuple((key, q) for key, q in part.outstanding if key in a.held)
        released = sum(q for key, q in part.outstanding if key in a.pending)
        expected = part.model_copy(update={"outstanding": retained, "uncommitted": part.uncommitted + released})
        if (
            a.name != b.name
            or b.pending
            or b.retests
            or b.held != a.held
            or b.emergency != (a.held if action == "EMERGENCY" else a.emergency)
            or a.limit.model_copy(update={"slices": (expected,)}) != b.limit
        ):
            raise ValueError("Unreconciled control")
