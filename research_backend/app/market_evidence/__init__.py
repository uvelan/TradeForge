"""Detached adverse-condition diagnostics. No access to the entry or protection path."""

from dataclasses import dataclass
from typing import Literal

from ..contracts_v2 import ID, Record, Snapshot, Stamp


class Sample(Record):
    snapshot: Snapshot
    observation: ID
    available_ms: Stamp
    metrics: tuple[tuple[ID, int], ...]


@dataclass(frozen=True)
class Finding:
    condition: str
    state: Literal["warning", "insufficient", "clear"]
    observed_ms: int
    citation: str


def detect(snapshot, case, sample, *, venues, checks):
    s = Snapshot.model_validate(snapshot)
    row = Sample.model_validate(sample)
    if row.snapshot != s or s.scope.venue not in venues or case not in checks:
        raise ValueError("Out of scope")
    required, predicate = checks[case]
    data = dict(row.metrics)
    if len(data) != len(row.metrics) or data.keys() - set(required.split()):
        raise ValueError("Unexpected fields")
    if (
        row.available_ms > s.scope.cutoff_ms
        or set(required.split()) != data.keys()
        or any(v < 0 or v >= 2**53 for v in data.values())
    ):
        return Finding(case, "insufficient", s.scope.cutoff_ms, "unavailable")
    return Finding(case, "warning" if predicate(**data) else "clear", row.available_ms, row.observation)


COMMON = {
    "A03": (
        "level peak current confirmed",
        lambda level, peak, current, confirmed: confirmed != 1 or peak > level >= current,
    ),
    "A14": (
        "generation expected sequence prior fresh",
        lambda generation, expected, sequence, prior, fresh: generation != expected or sequence <= prior or fresh != 1,
    ),
    "A15": (
        "matched adverse_bps control_bps",
        lambda matched, adverse_bps, control_bps: matched != 1 or adverse_bps > control_bps,
    ),
    "A16": ("directives signed cited", lambda directives, signed, cited: directives != 0 or signed != 1 or cited != 1),
    "A17": (
        "missing in_domain calibrated",
        lambda missing, in_domain, calibrated: missing != 0 or in_domain != 1 or calibrated != 1,
    ),
    "A18": (
        "held priced optional_available",
        lambda held, priced, optional_available: held > 0 and (priced != 1 or optional_available != 1),
    ),
}
