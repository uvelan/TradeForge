"""FX-only, descriptive evaluation of sealed offline receipts. No labels enter the replay."""

import hashlib
from pathlib import Path
from typing import Literal

from scripts.model_evaluation import Design, Digest, arms, claim_origins, claim_window

from ... import paper_baselines
from ...contracts_v2 import ID, Record, Stamp
from ...forex_evidence import Exposure
from ...forex_workspace import currencies
from ...investigations import forex
from ...research_agent import digest
from .. import collect, identity, read


class Control(Record):
    cell: arms.Cell
    origins: tuple[ID, ...]
    receipt: Digest
    side: Literal["BUY", "SELL"] | None
    spread: Stamp | None


def legacy(cell, instrument, assessment, origins) -> Control:
    """Freeze the native signal before resolving any repaired currency mapping."""
    cell = arms.Cell.model_validate(cell)
    if (
        cell.venue != "FX"
        or instrument["venue"] != "FX"
        or instrument["symbol"] != cell.instrument
        or assessment["at_ms"] != cell.cutoff_ms
        or assessment["order_authority"] is not False
    ):
        raise ValueError("Foreign or mismatched legacy evidence")
    side = paper_baselines.signal(instrument, assessment)
    spread = (assessment.get("features") or {}).get("spread")
    return Control(
        cell=cell,
        origins=origins,
        side=side,
        spread=spread,
        receipt=digest([cell.model_dump(), instrument, assessment, origins, side]),
    )


class Fixture(Record):
    evidence: Digest
    verdict: Literal["keep", "reject", "unavailable"]
    cost: Stamp
    latency_ms: Stamp


class Replay(Record):
    control: Control
    view: read.PairView
    structured: Fixture
    fixed: Fixture
    investigation: forex.Note | None
    exposure: Exposure
    investigation_cost: Stamp
    investigation_latency_ms: Stamp
    quote_available_ms: Stamp | None


class Settlement(Record):
    """Independently retained account receipt after a case. Costs already enter net_minor."""

    cell: arms.Cell
    arm: Literal["A", "B", "C", "D", "E"]
    reference: Digest
    resolved_ms: Stamp
    native_currency: ID
    portfolio: ID
    net_minor: int
    cost_minor: Stamp


def version():
    modules = (paper_baselines, identity, collect, read, forex, arms)
    content = [Path(module.__file__).read_bytes() for module in modules] + [Path(__file__).read_bytes()]
    return digest([hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() for raw in content])


def pins(grid, rows, design):
    return dict(
        FX=version(),
        data=digest([[c.model_dump() for c in grid], [r.model_dump(mode="json") for r in rows]]),
        config=digest(design.model_dump(mode="json")),
        vintage=design.vintage,
    )


def origin(claim):
    # One origin across versions and copies of the same source item.
    return digest([claim.origin, claim.id])


def _replay(cell, row):
    baseline = row.control
    snap = row.view.snapshot
    scope = snap.scope
    position = row.exposure
    if (
        baseline.cell != cell
        or cell.venue != "FX"
        or (scope.subject, scope.cutoff_ms, scope.venue) != (cell.instrument, cell.cutoff_ms, "FX")
        or position.snapshot != snap
        or row.view.evidence.snapshot != snap
        or currencies(cell.instrument) != (row.view.base.currency, row.view.quote.currency)
        or position.native_currency != row.view.quote.currency
    ):
        raise ValueError("Mismatched FX cut")
    evidence = digest(row.view.model_dump(mode="json"))
    if any(f.evidence != evidence for f in (row.structured, row.fixed)):
        raise ValueError("Different model evidence")
    note = row.investigation
    if note and (
        note.evidence != row.view
        or note.snapshot != snap
        or note.gap != baseline.side
        or note.portfolio != position.portfolio
    ):
        raise ValueError("Different investigation")
    discovered = tuple(sorted({origin(c) for c in row.view.evidence.claims}))
    missing = row.quote_available_ms is None or row.quote_available_ms > cell.cutoff_ms or baseline.spread is None

    # No hypothetical P&L is imputed from a native account snapshot.
    def observation(arm, state, origins, receipt, cost=0, latency=0, calls=0):
        return arms.Observation(
            cell=cell,
            arm=arm,
            state=state,
            origins=() if state == "unavailable" else origins,
            receipt=receipt,
            cost=cost,
            latency_ms=latency,
            calls=calls,
            net=None,
        )

    native = "no_trigger" if not baseline.side else "candidate"
    yield observation("A", native, baseline.origins, baseline.receipt)
    corrected = (
        "no_candidate"
        if not baseline.side
        else "no_outcome"
        if missing
        else "rejected"
        if row.view.gate != "clear"
        else "candidate"
    )
    yield observation("B", corrected, discovered, evidence)
    for arm, fixture in (("C", row.structured), ("D", row.fixed)):
        state = {"unavailable": "unavailable", "reject": "rejected", "keep": corrected}[fixture.verdict]
        yield observation(
            arm,
            state,
            discovered,
            digest([arm, fixture.model_dump()]),
            fixture.cost,
            fixture.latency_ms,
            int(arm == "D"),
        )
    if note is None:
        yield observation("E", "unavailable", (), digest(["missing", evidence]))
    else:
        state = (
            "unavailable"
            if note.result.decision in ("expired", "insufficient") or note.retrospective
            else corrected
            if note.result.decision == "observe"
            else "rejected"
        )
        yield observation(
            "E",
            state,
            discovered,
            digest(note.model_dump(mode="json")),
            row.investigation_cost,
            row.investigation_latency_ms,
            note.result.calls,
        )


def evaluate(grid, rows, adjudication, *, design, registered, registry, settlements=()):
    """Caller supplies an exclusive disposable registry and independently frozen lineage."""
    design = Design.model_validate(design)
    grid = tuple(map(arms.Cell.model_validate, grid))
    rows = tuple(map(Replay.model_validate, rows))
    if (
        design.venue != "FX"
        or design.code != version()
        or registered != pins(grid, rows, design)
        or not grid
        or len(grid) != len(rows)
        or any(c.cutoff_ms <= design.calibration_end + design.embargo_ms for c in grid)
        or len({(r.view.snapshot.profile, r.exposure.portfolio, r.exposure.native_currency) for r in rows}) != 1
    ):
        raise ValueError("Unregistered or mixed trial")
    origins = {origin(c) for row in rows for c in row.view.evidence.claims}
    origins.update(o for row in rows for o in row.control.origins)
    origins.update(digest(["episode", cell.instrument, cell.session]) for cell in grid)
    claim_window(registry, design, (cell.cutoff_ms for cell in grid), origins)
    outputs = tuple(o for c, r in zip(grid, rows, strict=True) for o in _replay(c, r))
    paid = {}
    for s in map(Settlement.model_validate, settlements):
        key = s.cell, s.arm
        if (
            key in paid
            or s.resolved_ms <= s.cell.cutoff_ms
            or s.portfolio != rows[0].exposure.portfolio
            or s.native_currency != rows[0].exposure.native_currency
        ):
            raise ValueError("Invalid account outcome")
        paid[key] = s
    joined = []
    for o in outputs:
        result = paid.pop((o.cell, o.arm), None)
        if result:
            if result.reference != o.receipt or o.state != "candidate":
                raise ValueError("Outcome not attached to an eligible receipt")
            o = o.model_copy(update={"net": result.net_minor, "cost": result.cost_minor + o.cost})
        joined.append(o)
    if paid:
        raise ValueError("Unknown settlement")
    # Adjudication is deliberately first consulted after every output is frozen.
    blocks = {}
    for cell in grid:
        for item in adjudication[cell]:
            if blocks.setdefault(item, cell.block) != cell.block:
                raise ValueError("Origin crosses independent blocks")
    if undiscovered := set(blocks) - origins:
        claim_origins(registry, design, undiscovered)
    report = arms.evaluate("FX", grid, joined, adjudication, registered)
    report["native"] = [
        dict(
            cell=c.model_dump(),
            account=r.exposure.model_dump(mode="json"),
            spread_points=r.control.spread,
            movement=r.view.movement.model_dump() if r.view.movement else None,
            gate=r.view.gate,
            delayed_quote=r.quote_available_ms is None or r.quote_available_ms > c.cutoff_ms,
            overlap=len(adjudication[c]) > 1,
            attribution="unresolved",
        )
        for c, r in zip(grid, rows, strict=True)
    ]
    report["arm_digest"] = report.pop("digest")
    return {**report, "digest": digest(report)}
