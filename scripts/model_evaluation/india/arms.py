"""India-only descriptive arm replay. No training, model client, portfolio mutation or adjudicated trigger."""

import hashlib
from pathlib import Path
from typing import Literal

from research_backend.app import india_filings, intraday_views, ownership_views, swing_views
from research_backend.app.contracts_v2 import ID, CaseKey, Record, Stamp
from research_backend.app.india33 import ownership_facts
from research_backend.app.india_news import collect, identity, read
from research_backend.app.investigations import india as investigation
from research_backend.app.investigations.india import Note
from research_backend.app.research_agent import digest

from .. import Digest
from ..arms import Cell, Observation, evaluate


class Control(Record):
    cell: Cell
    origins: tuple[ID, ...]
    receipt: Digest
    candidate: bool


def legacy(cell: Cell, symbol: str, desk: dict, *, candidate: bool) -> Control:
    """Freeze the uncorrected desk before the repaired reader runs. Never map wildcard headlines here."""
    if desk["cutoff"] != cell.cutoff_ms or desk["order_authority"] is not False or cell.venue == "FX":
        raise ValueError("Foreign legacy receipt")
    stories = desk["companies"][symbol]["news"]
    return Control(
        cell=cell,
        origins=tuple(sorted({s["id"] for s in stories})),
        candidate=candidate,
        receipt=digest([cell.model_dump(), symbol, desk, candidate]),
    )


class Ownership(Record):
    key: CaseKey
    firms: tuple[ownership_facts.Firm, ...]
    thesis: ownership_views.Thesis
    inventory: ownership_views.Inventory | None
    history: tuple[ownership_views.Journal, ...]


class Fixture(Record):
    """Structured estimate or fixed reviewer on this exact evidence. No synthetic trading profit."""

    evidence_sha256: Digest
    decision: Literal["keep", "reject", "unavailable"]
    cost: Stamp
    latency_ms: Stamp


class Replay(Record):
    control: Control
    view: read.NewsView
    strategy: Ownership | swing_views.Study | intraday_views.Tape
    structured: Fixture
    fixed: Fixture
    investigation: Note | None
    investigation_cost: Stamp
    investigation_latency_ms: Stamp


def _code(module):
    return hashlib.sha256(Path(module.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _strategy(row):
    snap = row.view.evidence.snapshot
    cell = row.control.cell
    if (cell.horizon, cell.instrument, cell.cutoff_ms, cell.venue) != (
        snap.scope.horizon,
        snap.scope.subject,
        snap.scope.cutoff_ms,
        snap.scope.venue,
    ):
        raise ValueError("Mismatched grid cell")
    study = row.strategy
    if isinstance(study, Ownership) and cell.horizon == "ownership":
        factors = ownership_views.factors(study.firms, cell.cutoff_ms)
        factor = next((f for f in factors if f.issuer == cell.instrument), None)
        if factor is None:
            raise ValueError("Unranked ownership issuer")
        actual = ownership_views.panel(
            row.view, study.key, factor, study.thesis, study.inventory, study.history, now_ms=cell.cutoff_ms
        )
        return actual, actual.queue in ("buy", "add", "partial-sell", "sell"), None
    if isinstance(study, swing_views.Study) and study.snapshot == snap:
        actual = swing_views.screen(study)
        return actual, actual.state == "ready", None
    if isinstance(study, intraday_views.Tape) and cell.horizon == "intraday":
        # The evidence cut is the decision, while the tape may extend through the exit.
        outcome = study.snapshot
        if (
            snap.position > outcome.position
            or cell.cutoff_ms > outcome.scope.cutoff_ms
            or snap.scope.model_copy(update={"cutoff_ms": outcome.scope.cutoff_ms}) != outcome.scope
            or (snap.profile, snap.principal, snap.epochs) != (outcome.profile, outcome.principal, outcome.epochs)
        ):
            raise ValueError("Foreign or incomplete outcome tape")
        actual, _ = intraday_views.compare(study)
        return actual, actual.entry_paise is not None, actual.net_paise
    raise ValueError("Strategy absent or wrong snapshot")


def pins(rows: tuple[Replay, ...]) -> dict[str, str]:
    rows = tuple(Replay.model_validate(r) for r in rows)
    if {r.control.cell.horizon for r in rows} != {"ownership", "swing", "intraday"}:
        raise ValueError("All three implemented horizons required")
    return dict(
        L1=_code(ownership_facts),
        L2=_code(ownership_views),
        I1=_code(intraday_views),
        S1=_code(swing_views),
        NI1=_code(identity),
        NI2=_code(collect),
        NI3=_code(read),
        P08=_code(india_filings),
        LI=_code(investigation),
        data=digest([r.model_dump(mode="json") for r in rows]),
        config=digest(
            [
                [
                    r.view.window.model_dump(),
                    r.strategy.rules.model_dump()
                    if not isinstance(r.strategy, Ownership)
                    else r.strategy.thesis.model_dump(),
                ]
                for r in rows
            ]
        ),
    )


def _replay(row):
    cell = row.control.cell

    def observation(arm, state, origins, payload, cost=0, latency=0, calls=0, net=None):
        return Observation(
            cell=cell,
            arm=arm,
            state=state,
            origins=origins,
            cost=cost,
            latency_ms=latency,
            calls=calls,
            net=net,
            receipt=digest([arm, cell.model_dump(), payload]),
        )

    # The old receipt is sealed independently. New mappings and model outputs cannot create its trigger.
    old = row.control
    yield observation(
        "A",
        "no_trigger" if not old.origins else "no_outcome" if old.candidate else "no_candidate",
        old.origins,
        old.model_dump(),
    )
    actual, candidate, net = _strategy(row)
    origins = tuple(sorted({c.origin for c in row.view.evidence.claims}))
    snap = row.view.evidence.snapshot
    evidence = digest(row.view.model_dump(mode="json"))
    base = [evidence, digest(actual.model_dump(mode="json"))]
    expires = min(snap.expires_ms, row.view.window.expires_ms)
    if isinstance(actual, ownership_views.Panel):
        expires = min(expires, actual.case.snapshot.expires_ms)
    incomplete = (
        row.view.evidence.omissions
        or row.view.conflicts
        or row.view.retractions
        or row.view.unresolved
        or row.view.window.start_ms > cell.cutoff_ms
        or cell.cutoff_ms >= expires
        or any(
            c.state not in ("complete", "verified_empty") or c.complete_from_ms > row.view.window.start_ms
            for c in row.view.evidence.coverage
        )
        or getattr(actual, "state", None) == "unavailable"
        or getattr(actual, "status", None) == "unavailable"
    )
    if incomplete:
        origins = ()

    def retrospective(latency):
        if not isinstance(actual, intraday_views.Result) or actual.entry_paise is None:
            return False
        completed = cell.cutoff_ms + latency
        return not (
            actual.signal_position <= snap.position
            and actual.decision_ms <= cell.cutoff_ms
            and completed <= actual.signal_ms + 45_000
            and completed < actual.entry_bound_ms
        )

    state = (
        "unavailable"
        if incomplete
        else "no_trigger"
        if not origins
        else "no_candidate"
        if not candidate
        else "no_outcome"
        if net is None or retrospective(0)
        else "candidate"
    )
    observed = net if state == "candidate" else None
    yield observation("B", state, origins, base, net=observed)
    for arm, fixture in (("C", row.structured), ("D", row.fixed)):
        if fixture.evidence_sha256 != evidence:
            raise ValueError("Stale model fixture")
        if state in ("unavailable", "no_trigger", "no_candidate"):
            yield observation(arm, state, origins, base)
            continue
        choice = fixture.decision if cell.cutoff_ms + fixture.latency_ms < expires else "unavailable"
        status = {"reject": "rejected", "unavailable": "unavailable", "keep": state}[choice]
        if status != "unavailable" and retrospective(fixture.latency_ms):
            status = "no_outcome"
        yield observation(
            arm,
            status,
            () if status == "unavailable" else origins,
            [*base, fixture.model_dump()],
            fixture.cost,
            fixture.latency_ms,
            int(arm == "D"),
            observed if status == "candidate" else None,
        )
    note = row.investigation
    if note is None and (row.investigation_cost or row.investigation_latency_ms):
        raise ValueError("Investigation receipt missing")
    if note is not None and (
        note.snapshot != snap
        or note.filing.horizon != cell.horizon
        or note.result.calls > 3
        or note.result.reads > 6
        or note.tools != ("analyze_news",)
        or note.expires_ms != min(expires, note.result.expires)
        or note.disposition != "abstain"
        and (
            note.result.cause != "verified"
            or snap.id not in note.result.citations
            or note.result.decision in ("insufficient", "expired")
            or note.filing.status in ("unavailable", "disputed")
        )
        or not set(note.filing.citations) <= {c.citation for c in row.view.evidence.claims}
        or isinstance(actual, ownership_views.Panel)
        and (
            note.panel_vector != actual.vector
            or note.queue != actual.queue
            or (note.case, note.version, note.portfolio)
            != (actual.case.case_id, actual.case.version, actual.case.portfolio)
        )
    ):
        raise ValueError("Unbound investigation")
    if state in ("unavailable", "no_trigger", "no_candidate"):
        if note is not None:
            raise ValueError("Unexpected investigation")
        yield observation("E", state, origins, base)
    elif note is None:
        yield observation("E", "unavailable", (), base)
    else:
        status = (
            "unavailable"
            if note.disposition == "abstain" or note.expires_ms <= cell.cutoff_ms + row.investigation_latency_ms
            else "no_outcome"
            if retrospective(row.investigation_latency_ms)
            else "rejected"
            if note.disposition in ("reject", "review", "wait")
            else state
        )
        yield observation(
            "E",
            status,
            () if status == "unavailable" else origins,
            [*base, note.fingerprint],
            row.investigation_cost,
            row.investigation_latency_ms,
            note.result.calls,
            observed if status == "candidate" else None,
        )


def report(grid, rows, adjudication, expected):
    rows = tuple(Replay.model_validate(r) for r in rows)
    grid = tuple(grid)
    frozen = pins(rows)
    if frozen != expected or tuple(r.control.cell for r in rows) != grid:
        raise ValueError("Changed strategy, input, configuration or population")
    observations = tuple(o for row in rows for o in _replay(row))
    if frozen != pins(rows):
        raise ValueError("Concurrent replay drift")
    return evaluate("INDIA", grid, observations, adjudication, frozen)


def verify(sealed, grid, rows, adjudication, expected):
    if digest(sealed) != digest(report(grid, rows, adjudication, expected)):
        raise ValueError("Evaluation drift")
