"""Synthetic exposure studies against the actual offline portfolio callback."""
from dataclasses import FrozenInstanceError, replace

import pytest

from research_backend.app.replay.clock import Access, Quote, Tick
from research_backend.app.replay.exposure import Guard
from research_backend.app.replay.opportunities import Parent
from research_backend.app.replay.portfolio import Check, Event, Limits, simulate

LIMITS = Limits(100_000, 5, 3000, 3000, 3000, 5, 0)
ACCESS = Access("S", 0, 80_000, True, True, "g", 0, 80_000, 80_000, True, True, 1000)
VIEW = Check("C", "proposal", Tick(100, 2), 1, ("A",), (), (), 149, 10_000, 25, None)


def _event(symbol, at, spread=1, *, flatten=False):
    q = Quote(f"{symbol}{at}", at, at, Tick(at, 1), 1000, 1000+spread, 1000, 1000, True)
    return Event(symbol, Tick(at, 2), q, ACCESS, flatten=flatten)


def _run(symbols, events, guard=None, limits=LIMITS):
    parents = tuple(Parent(s, s, 0, "BUY", 950, 1050, True, s) for s in symbols)
    return simulate(parents, tuple(events), limits, overlay=guard)


@pytest.mark.parametrize("study", ["hold_only", "full"])
def test_competing_proposals_recheck_after_commit_and_fill_preserves_slot(study):
    tape = [_event("A", 10), _event("A", 260), _event("C", 300), _event("B", 300),
            _event("B", 550), _event("A", 600, flatten=True), _event("B", 600, flatten=True)]
    guard = Guard(study, "competition")
    report = _run("CBA", tape, guard)
    assert report.peak_holds == 2
    assert [r.reason for r in report.results] == ["TIME", "TIME", "RISK_MAX_HOLDS"]
    history = guard.history
    assert [r.decision_id for r in history] == list(range(1, len(history)+1))
    second = [r for r in history if r.view.parent == "B"]
    assert [r.view.stage for r in second] == ["proposal", "recheck", "reservation", "fill"]
    assert second[-1].holds == 2 and second[-1].decision.status == "PROVEN"
    assert second[-1].view.pending == ("B",) and second[-1].view.opened == ("A",)
    proposal, recheck = [r for r in history if r.view.parent == "C"]
    assert recheck.prior_id == proposal.decision_id and proposal.prior_id is None
    assert proposal.view.revision + 1 == recheck.view.revision
    assert proposal.decision.status == "PROVEN" and recheck.decision.status == "DENIED"
    assert proposal.holds == 1 and recheck.holds == 2
    replay = Guard(study, "competition")
    assert _run("ABC", reversed(tape), replay) == report
    assert replay.history == history


@pytest.mark.parametrize(("risk", "spread", "gross", "reason"), [
    (1490, 25, 149, "RISK_PASS"), (1491, 25, 150, "RISK_GROSS_LIMIT"),
    (1500, 25, 150, "RISK_GROSS_LIMIT"), (1490, 26, 149, "RISK_COST_HIGH"),
])
def test_exact_native_rounding_and_spread(risk, spread, gross, reason):
    guard = Guard("full", "bounds")
    view = replace(VIEW, held_cents=risk, capital_cents=100_000, spread=spread)
    assert guard(view).reason == reason
    assert guard.history[0].gross_bps == gross
    assert Guard("hold_only", "control")(view).status == "PROVEN"


def test_spread_only_exclusion_is_not_a_slot_effect():
    tape = [_event("A", 100, 26), _event("A", 350, 26), _event("A", 400, flatten=True)]
    baseline = _run("A", tape)
    assert baseline.results[0].status == "settled"
    assert _run("A", tape, Guard("hold_only", "hold")) == baseline
    full = Guard("full", "full")
    assert _run("A", tape, full).results[0].reason == "RISK_COST_HIGH"
    assert all(r.reasons == ("RISK_COST_HIGH",) for r in full.history)


def test_fill_uses_new_spread_and_preserves_native_refusal():
    tape = [_event("A", 100, 25), _event("A", 350, 26)]
    guard = Guard("full", "drift")
    assert _run("A", tape, guard).results[0].reason == "RISK_INCREASE"
    assert guard.history[-1].reasons == ("RISK_INCREASE", "RISK_COST_HIGH")
    assert guard.history[-1].view.stage == "fill"
    assert guard.history[-1].view.spread == 26
    assert guard.history[-2].view.spread == 25


def test_unpriced_and_native_priority_are_both_visible():
    guard = Guard("full", "unpriced")
    view = replace(VIEW, opened=("B",), unavailable=("B",), spread=26, held_cents=150)
    assert guard(view).reason == "RISK_UNPRICED"
    assert guard.history[-1].reasons == ("RISK_UNPRICED", "RISK_MAX_HOLDS", "RISK_GROSS_LIMIT", "RISK_COST_HIGH")
    outage = Event("A", Tick(300, 1), None, ACCESS, interrupted=True)
    tape = [_event("A", 10), _event("A", 260), outage, _event("B", 310), _event("A", 400)]
    actual = Guard("full", "outage")
    report = _run("AB", tape, actual)
    assert report.results[0].reason == "RECOVERY"
    assert report.results[1].reason == "UNPRICED"
    assert actual.history[-1].reasons == ("UNPRICED", "RISK_UNPRICED")


@pytest.mark.parametrize("study", ["full", "hold_only"])
def test_partial_preserves_both_obligations_and_blocks_conversion(study):
    guard = Guard(study, "partial")
    for stage in ("proposal", "recheck", "reservation"):
        assert guard(replace(VIEW, stage=stage)).status == "PROVEN"
    partial = replace(VIEW, stage="fill", revision=2, pending=("C",), opened=("C",), tick=Tick(500, 1))
    assert guard(partial).reason == "PARTIAL_UNSUPPORTED"
    assert guard.history[-1].holds == 2 and guard.history[-1].view.held_cents == VIEW.held_cents
    assert Guard(study, "unavailable")(replace(VIEW, held_cents=None)).reason == "UNKNOWN_HEADROOM"


def test_stale_approvals_and_ledger_rewrites_fail_closed():
    guard = Guard("full", "stale")
    guard(VIEW)
    guard(replace(VIEW, stage="recheck"))
    before = guard.history
    with pytest.raises(ValueError, match="fresh recheck"):
        guard(replace(VIEW, stage="reservation", revision=2, opened=("B",)))
    with pytest.raises(ValueError, match="stale ledger"):
        guard(replace(VIEW, held_cents=148))
    with pytest.raises(ValueError, match="stale exposure"):
        guard(replace(VIEW, tick=Tick(90, 1)))
    with pytest.raises(FrozenInstanceError):
        before[0].view.held_cents = 0
    assert guard.history == before
