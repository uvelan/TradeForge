"""Offline model evaluation. The registry never unlocks operational use."""

import hashlib
from math import comb
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from research_backend.app.contracts_v2 import ID, Record, Stamp, Venue

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Positive = Annotated[int, Field(gt=0, le=2**53 - 1)]
Ppm = Annotated[int, Field(ge=0, le=1000000)]


class Design(Record):
    venue: Venue
    strategy: Digest
    prompt: Digest
    baseline: Digest
    code: Digest
    costs: Digest
    features: tuple[ID, ...] = Field(min_length=1)
    vintage: Digest
    finalist: Digest
    attempts: tuple[Digest, ...] = Field(min_length=1)
    objective: Literal["binary", "regression", "lambdarank", "multiclass", "huber"]
    horizon_ms: Positive
    embargo_ms: Positive
    train_end: Stamp
    tune_end: Stamp
    calibration_end: Stamp
    minimum_blocks: int = Field(ge=2, le=10000)
    min_net_minor: Positive
    tolerance_minor: Stamp
    alpha_ppm: int = Field(gt=0, le=50000)
    power_ppm: int = Field(ge=800000, le=1000000)

    @model_validator(mode="after")
    def freeze(self):
        if (
            not self.train_end + self.embargo_ms < self.tune_end < self.calibration_end - self.embargo_ms
            or self.finalist not in self.attempts
            or len(set(self.attempts)) != len(self.attempts)
            or len(set(self.features)) != len(self.features)
        ):
            raise ValueError("Design not frozen")
        return self


class Observation(Record):
    venue: Venue
    origin: ID
    block: ID
    start: Stamp
    available: Stamp
    cutoff: Stamp
    label_end: Stamp
    resolved: Stamp
    probability_ppm: Ppm | None
    positive: bool
    cost: Stamp
    incumbent_net: int
    challenger_net: int
    safety_loss: Stamp

    @model_validator(mode="after")
    def temporal(self):
        if not self.start <= self.available <= self.cutoff < self.label_end <= self.resolved:
            raise ValueError("Noncausal row")
        return self


def retrieve(rows, venue, cutoff):
    """Resolve comparable episodes before any summary, label or embedding is exposed."""
    if type(cutoff) != int:
        raise ValueError("Missing clock")
    return tuple(r for r in map(Observation.model_validate, rows) if r.venue == venue and r.resolved <= cutoff)


def holm(raw):
    if not raw or any(type(p) not in (float, int) or not 0 <= p <= 1 for p in raw):
        raise ValueError("Invalid family")
    adjusted = [1.0] * len(raw)
    floor = 0.0
    for rank, i in enumerate(sorted(range(len(raw)), key=raw.__getitem__)):
        floor = max(floor, min(1.0, raw[i] * (len(raw) - rank)))
        adjusted[i] = floor
    return tuple(adjusted)


def _score(design, rows):
    blocks = {}
    brier = 0
    covered = 0
    for row in rows:
        if row.probability_ppm is not None:
            if design.objective != "binary":
                raise ValueError("Not a calibrated probability")
            covered += 1
            brier += (row.probability_ppm / 1000000 - int(row.positive)) ** 2
        blocks.setdefault(row.block, []).append(row.challenger_net - row.incumbent_net - design.min_net_minor)
    n = len(blocks)
    wins = sum(sum(v) > 0 for v in blocks.values())
    raw = sum(comb(n, k) for k in range(wins, n + 1)) / 2**n
    adj = holm((raw,) + (1.0,) * (len(design.attempts) - 1))[0]
    reasons = []
    if n < design.minimum_blocks:
        reasons.append("underpowered")
    if adj >= design.alpha_ppm / 1000000:
        reasons.append("inconclusive")
    if max(r.safety_loss for r in rows) > design.tolerance_minor:
        reasons.append("safety")
    if design.objective == "binary" and covered < len(rows):
        reasons.append("missing_forecast")
    return dict(
        population=len(rows),
        covered=covered,
        brier=brier / covered if covered else None,
        blocks=n,
        raw=raw,
        adjusted=adj,
        cost=sum(r.cost for r in rows),
        incumbent=sum(r.incumbent_net for r in rows),
        challenger=sum(r.challenger_net for r in rows),
        status="HOLD",
        reasons=tuple(reasons),
    )


def claim_origins(registry, design, origins):
    market = "FX" if design.venue == "FX" else "INDIA"
    events = sorted(set(origins))
    if not events or any(type(o) != str or not o for o in events):
        raise ValueError("Missing event lineage")
    for event in events:
        key = hashlib.sha256(event.encode("utf8")).hexdigest()
        with (registry / f"{market}-origin-{key}.used").open("xb") as consumed:
            consumed.write(design.vintage.encode("ascii"))


def claim_window(registry: Path, design: Design, cutoffs, origins):
    """Burn the vintage and independent market clock slots before scoring.

    Exclusive files deliberately survive an interrupted or rejected registration.
    A new finalist, dataset label, ordering or copied row cannot recycle an inspected point.
    """
    path = registry / design.vintage
    with path.open("xb") as record:
        record.write(design.model_dump_json().encode())
    slots = sorted(set(cutoffs))
    if not slots or any(type(t) != int or t < 0 for t in slots):
        raise ValueError("Missing observation window")
    claim_origins(registry, design, origins)
    for cutoff in slots:
        with (registry / f"{design.venue}-{cutoff}.used").open("xb") as slot:
            slot.write(design.vintage.encode("ascii"))
    return path


def evaluate(design, folds, now, *, venues, registry: Path):
    """Use a dedicated test-only registry. Claim each sealed vintage before inspecting outcomes."""
    design = Design.model_validate(design)
    if design.venue not in venues or type(now) != int or len(folds) != 4:
        raise ValueError("Wrong market, clock or incomplete folds")
    folds = tuple(tuple(rows) for rows in folds)
    path = claim_window(registry, design, (row.cutoff for row in folds[-1]), (row.origin for row in folds[-1]))
    groups = set()
    past_blocks = set()
    lower = -1
    for rows, upper in zip(folds, (design.train_end, design.tune_end, design.calibration_end, now), strict=True):
        checked = tuple(map(Observation.model_validate, rows))
        if not checked or len(checked) > 100000:
            raise ValueError("Missing fold")
        for row in checked:
            if (
                row.venue != design.venue
                or row.origin in groups
                or row.block in past_blocks
                or not lower < row.start
                or row.resolved > upper
                or row.label_end - row.cutoff != design.horizon_ms
            ):
                raise ValueError("Contaminated or incomplete vintage")
            groups.add(row.origin)
        past_blocks.update(r.block for r in checked)
        lower = upper + design.embargo_ms
    report = _score(design, checked)
    report["registration"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return report
