"""Synthetic independent opportunities. Only adjudication knows the event missed by every arm."""

from copy import deepcopy

import pytest
from test_v5_india_identity import notice
from test_v5_india_intraday import MINUTE, START, tape, tick
from test_v5_india_investigation import doc, prepared
from test_v5_india_ownership import fixture
from test_v5_india_read import view
from test_v5_india_swing import study

from research_backend.app.investigations.india import investigate
from research_backend.app.markets import research_lab as lab
from research_backend.app.research_agent import digest
from scripts.model_evaluation.arms import Cell
from scripts.model_evaluation.india.arms import Fixture, Ownership, Replay, legacy, pins, report, verify


def trial(monkeypatch):
    retained = []
    monkeypatch.setattr(lab.intelligence, "enrich", lambda rows, *_: [dict(r, sector="sector") for r in rows])
    monkeypatch.setattr(lab.intelligence, "facts", lambda venue, cutoff, limit: retained[:limit])
    agent, original, options = prepared("ownership")
    note = investigate(agent, original, (doc(),), **options)
    _, key, factor, thesis, inventory = fixture()
    ownership = Ownership(
        key=key.model_copy(update=dict(case_id=note.case)),
        factor=factor,
        thesis=thesis,
        inventory=inventory,
        history=(),
    )
    swing = study()
    active = tape(ticks=(tick(START + 35 * MINUTE + 20), tick(START + 50 * MINUTE + 20, 1030)))
    inactive = tape(volume=149)
    observations = []
    for i, source in enumerate((ownership, swing, active, inactive, study(volume=149))):
        snap = original.evidence.snapshot if i == 0 else source.snapshot
        horizon = snap.scope.horizon
        cell = Cell(
            venue="NSE",
            instrument="issuer",
            session=f"day{i}",
            horizon=horizon,
            cutoff_ms=snap.scope.cutoff_ms,
            block=f"block{i}",
        )
        target = dict(
            symbol="EXAMPLE", kind="NEWS", known=20, title="Results", source="source", published="today", id="filing"
        )
        retained[:] = [dict(target, symbol="*" if i == 0 else "EXAMPLE")]
        if i == 1:
            retained[:0] = [dict(target, symbol="other", id=str(j), known=30) for j in range(513)]
        if i == 4:
            retained.clear()
        old = legacy(cell, "EXAMPLE", lab.desk("NSE", ["EXAMPLE"], cell.cutoff_ms), candidate=i < 3)
        corrected = original if i == 0 else view(() if i == 4 else (notice(),), snap=snap, purpose="model")
        tested = Fixture(
            evidence_sha256=digest(corrected.model_dump(mode="json")), decision="keep", cost=1, latency_ms=1
        )
        observations.append(
            Replay(
                control=old,
                view=corrected,
                strategy=source,
                structured=tested,
                fixed=tested.model_copy(update=dict(decision="reject")),
                investigation=note if not i else None,
                investigation_cost=3 if not i else 0,
                investigation_latency_ms=2 if not i else 0,
            )
        )
    grid = tuple(r.control.cell for r in observations)
    truth = {cell: ("filing",) if i < 4 else ("missed",) for i, cell in enumerate(grid)}
    return grid, tuple(observations), truth


def test_three_real_strategy_arms_preserve_controls_and_missed_events(monkeypatch):
    grid, rows, truth = trial(monkeypatch)
    lineage = pins(rows)
    result = report(grid, rows, truth, lineage)
    assert result["market"] == "INDIA" and result["status"] == "HOLD" and result["missed_by_all"] == 1
    assert result["arms"]["A"]["discovered"] == 2 and result["arms"]["B"]["discovered"] == 4
    assert result["arms"]["B"]["states"]["no_candidate"] == 1
    assert result["arms"]["B"]["states"]["no_trigger"] == 1
    assert result["arms"]["B"]["net_observed"] == 6
    assert result["arms"]["E"]["calls"] == 3 and result["arms"]["E"]["states"]["unavailable"] == 2
    assert set(result["pairs"]) == {"AB", "BC", "CD", "DE"}
    verify(result, grid, rows, truth, lineage)
    reassigned = report(grid, rows, dict(truth) | {grid[0]: ("different",)}, lineage)
    assert result["arms"]["A"]["receipts"] == reassigned["arms"]["A"]["receipts"]
    altered = deepcopy(result)
    altered["arms"]["B"]["discovered"] += 1
    with pytest.raises(ValueError):
        verify(altered, grid, rows, truth, lineage)


def test_stale_dependencies_missing_grid_and_foreign_note(monkeypatch):
    grid, rows, truth = trial(monkeypatch)
    original = pins(rows)
    for name in ("L1", "L2", "S1", "I1", "NI1", "NI2", "NI3", "P08", "LI", "data", "config"):
        with pytest.raises(ValueError):
            report(grid, rows, truth, dict(original) | {name: "0" * 64})
    with pytest.raises(ValueError):
        report(grid, rows[:-1], truth, original)
    with pytest.raises(ValueError):
        pins((rows[0], rows[2]))
    for change in (
        dict(investigation=rows[0].investigation),
        dict(structured=rows[1].structured.model_copy(update=dict(evidence_sha256="0" * 64))),
    ):
        changed = rows[:1] + (rows[1].model_copy(update=change),) + rows[2:]
        with pytest.raises(ValueError):
            report(grid, changed, truth, pins(changed))


def test_scope_expiry_and_incomplete_evidence_never_create_triggers(monkeypatch):
    grid, rows, truth = trial(monkeypatch)
    old = rows[2]
    coverage = old.view.evidence.coverage[0].model_copy(update={"state": "partial"})
    evidence = old.view.evidence.model_copy(update={"coverage": (coverage,)})
    partial = old.view.model_copy(update={"evidence": evidence})
    key = digest(partial.model_dump(mode="json"))
    reduced = old.model_copy(
        update=dict(
            view=partial,
            structured=old.structured.model_copy(update=dict(evidence_sha256=key)),
            fixed=old.fixed.model_copy(update=dict(evidence_sha256=key)),
        )
    )
    changed = rows[:2] + (reduced,) + rows[3:]
    arms = report(iter(grid), changed, truth, pins(changed))["arms"]
    assert arms["A"]["receipts"] == report(grid, rows, truth, pins(rows))["arms"]["A"]["receipts"]
    assert arms["B"]["states"]["unavailable"] == 1 and arms["B"]["net_observed"] == 0
    assert arms["D"]["calls"] == 2
    late = rows[0].model_copy(
        update=dict(investigation_latency_ms=45, fixed=rows[0].fixed.model_copy(update=dict(latency_ms=45)))
    )
    changed = (late,) + rows[1:]
    arms = report(grid, changed, truth, pins(changed))["arms"]
    assert arms["D"]["states"]["unavailable"] == 1 and arms["D"]["calls"] == 3
    assert arms["E"]["states"]["unavailable"] == 3 and arms["E"]["calls"] == 3
    for field, value in (("portfolio", "foreign"), ("case", "foreign"), ("tools", ("other",))):
        note = rows[0].investigation.model_copy(update={field: value})
        changed = (rows[0].model_copy(update={"investigation": note}),) + rows[1:]
        with pytest.raises(ValueError, match="Unbound investigation"):
            report(grid, changed, truth, pins(changed))


@pytest.mark.parametrize("offline", [True, False])
def test_second_horizon_coordinator_waits_or_abstains(monkeypatch, offline):
    grid, rows, truth = trial(monkeypatch)
    agent, current, options = prepared("swing", **({"offline_model": None} if offline else {}))
    note = investigate(agent, current, (doc(),), **options)
    source = study()
    dates = tuple(range(10, 74))
    peers = tuple(
        peer.model_copy(
            update=dict(
                bars=tuple(
                    b.model_copy(update=dict(close_ms=t, known_ms=t + 1)) for b, t in zip(peer.bars, dates, strict=True)
                )
            )
        )
        for peer in source.sector
    )
    strategy = source.model_copy(update=dict(snapshot=note.snapshot, sector=peers, sessions=dates))
    cell = grid[1].model_copy(update=dict(cutoff_ms=note.snapshot.scope.cutoff_ms))
    truth[cell] = truth.pop(grid[1])
    grid = grid[:1] + (cell,) + grid[2:]
    old = legacy(cell, "EXAMPLE", lab.desk("NSE", ["EXAMPLE"], cell.cutoff_ms), candidate=True)
    key = digest(current.model_dump(mode="json"))
    row = rows[1].model_copy(
        update=dict(
            strategy=strategy,
            view=current,
            control=old,
            investigation=note,
            investigation_cost=note.result.calls,
            investigation_latency_ms=2,
            fixed=rows[1].fixed.model_copy(update=dict(evidence_sha256=key)),
            structured=rows[1].structured.model_copy(update=dict(evidence_sha256=key)),
        )
    )
    rows = rows[:1] + (row,) + rows[2:]
    arm = report(grid, rows, truth, pins(rows))["arms"]["E"]
    assert arm["calls"] == 3 + note.result.calls
    assert arm["states"]["unavailable"] == (2 if offline else 1)
    if not offline:
        assert arm["states"]["rejected"] == 1
