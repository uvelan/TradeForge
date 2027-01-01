"""Synthetic independent opportunities. Only adjudication knows the event missed by every arm."""

from copy import deepcopy
from dataclasses import replace

import pytest
from test_v5_india_identity import notice, snapshot
from test_v5_india_intraday import MINUTE, START, tape, tick
from test_v5_india_investigation import doc, prepared
from test_v5_india_ownership import fixture
from test_v5_india_read import view
from test_v5_india_swing import study

from research_backend.app.india33.ownership import examples
from research_backend.app.investigations.india import investigate
from research_backend.app.markets import research_lab as lab
from research_backend.app.ownership_views import factors, panel
from research_backend.app.research_agent import digest
from scripts.model_evaluation.arms import Cell
from scripts.model_evaluation.india.arms import Fixture, Ownership, Replay, legacy, pins, report, verify


def population():
    # Map the legacy engineering fixture onto the same synthetic clock as the saved coordinator.
    def shift(report):
        year = int(report.period[:4]) - 57
        return replace(report, period=f"{year}" + report.period[4:], published=70, received=75)

    universe = tuple(
        replace(
            firm,
            issuer=f"company-{i}",
            annual=tuple(map(shift, firm.annual)),
            quarterly=tuple(map(shift, firm.quarterly)),
            snapshot=replace(firm.snapshot, period="1970-01-01", published=89, received=90),
        )
        for i, firm in enumerate(examples())
        if firm.kind == "operating"
    )
    leader = factors(universe, 100)[0]
    assert leader.score >= 0.8
    return tuple(replace(f, issuer="issuer") if f.issuer == leader.issuer else f for f in universe)


def trial(monkeypatch):
    retained = []
    monkeypatch.setattr(lab.intelligence, "enrich", lambda rows, *_: [dict(r, sector="sector") for r in rows])
    monkeypatch.setattr(lab.intelligence, "facts", lambda venue, cutoff, limit: retained[:limit])
    agent, original, options = prepared("ownership")
    _, key, _, thesis, inventory = fixture()
    key = key.model_copy(update=dict(case_id=agent.task.case))
    firms = population()
    factor = next(f for f in factors(firms, 100) if f.issuer == "issuer")
    options["ownership"] = lambda: panel(original, key, factor, thesis, inventory, (), now_ms=101)
    note = investigate(agent, original, (doc(),), **options)
    ownership = Ownership(
        key=key,
        firms=firms,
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
        if horizon == "intraday":
            snap = snapshot(START + 35 * MINUTE + 1, position=30, horizon="intraday").model_copy(
                update={"id": "decision"}
            )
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


def test_changed_peer_statements_reopen_strategy_and_ownership_note(monkeypatch):
    grid, rows, truth = trial(monkeypatch)
    replay = rows[0]
    strategy = replay.strategy
    # An incomplete universe drops below the incumbent minimum peer count.
    firms = tuple(f for f in strategy.firms if f.issuer == "issuer")
    assert len(firms) == 1
    thinner = strategy.model_copy(update=dict(firms=firms))
    changed = (replay.model_copy(update=dict(strategy=thinner)),) + rows[1:]
    with pytest.raises(ValueError, match="Changed strategy"):
        report(grid, changed, truth, pins(rows))
    with pytest.raises(ValueError, match="Unbound investigation"):
        report(grid, changed, truth, pins(changed))


@pytest.mark.parametrize(
    "cut_offset,entry_offset,latency,post_entry,baseline,model_net",
    [
        (1, 20, 18, False, 6, 6),  # Completion just before the first verified ask/trade.
        (1, 20, 19, False, 6, None),  # An equal timestamp does not prove order.
        (1, 20, 20, False, 6, None),
        (45_000, 46_000, 1, False, 6, None),  # Crossing the native deadline before the ask.
        (60_000, 20, 2, True, None, None),  # New publication cannot explain an earlier entry.
        (25 * MINUTE, 20, 2, False, None, None),  # Old end-of-replay evidence cut.
    ],
)
def test_intraday_credit_requires_timely_evidence_and_inference(
    monkeypatch, cut_offset, entry_offset, latency, post_entry, baseline, model_net
):
    grid, rows, truth = trial(monkeypatch)
    at = START + 35 * MINUTE
    original = rows[2]
    decision = snapshot(
        cutoff=at + cut_offset, position=30 if cut_offset < entry_offset else 100, horizon="intraday"
    ).model_copy(update={"id": "decision"})
    event = (
        notice(published_ms=at + 30, received_ms=at + 31, parsed_ms=at + 32, committed_by_ms=at + 33)
        if post_entry
        else notice()
    )
    agent, cut, options = prepared("intraday", rows=(event,), decision=decision)
    note = investigate(agent, cut, (doc(committed=22, verified_ms=at + 35 if post_entry else 50),), **options)
    assert note.disposition == "watch"
    model = Fixture(evidence_sha256=digest(cut.model_dump(mode="json")), decision="keep", cost=1, latency_ms=latency)
    outcome = tape(ticks=(tick(at + entry_offset), tick(at + 15 * MINUTE + 20, 1030)))
    cell = grid[2].model_copy(update={"cutoff_ms": decision.scope.cutoff_ms})
    truth[cell] = truth.pop(grid[2])
    grid = grid[:2] + (cell,) + grid[3:]
    old = legacy(cell, "EXAMPLE", lab.desk("NSE", ["EXAMPLE"], cell.cutoff_ms), candidate=True)
    updated = original.model_copy(
        update=dict(
            control=old,
            view=cut,
            strategy=outcome,
            structured=model,
            fixed=model,
            investigation=note,
            investigation_cost=3,
            investigation_latency_ms=latency,
        )
    )
    rows = rows[:2] + (updated,) + rows[3:]
    result = report(grid, rows, truth, pins(rows))
    outputs = result["ledger"][2]["outputs"]
    assert outputs[1]["net"] == baseline
    for arm in outputs[2:]:
        assert arm["net"] == model_net
        assert arm["state"] == ("candidate" if model_net is not None else "no_outcome")
