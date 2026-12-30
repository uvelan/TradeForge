"""Synthetic sealed sessions for the paired research and release-review boundaries."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta

import pytest

from research_backend.app.replay import attribution
from research_backend.app.replay.clock import Tick, Uncertainty
from research_backend.app.replay.portfolio import Report, Result
from research_backend.app.replay.qualification import GATES, Artifact, Branch, Lineage, Registry, Session, Trial

FLAT = Branch(0, (), 0, 0)


def fixture(count=30, trades=100):
    days = tuple((date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(count))
    trial = Trial("study", "candidate-v1", days, "cohort", 100, 500, 200)
    rows = []
    for i, day in enumerate(days):
        parents = tuple(f"p{j}" for j in range(i, trades, count))
        candidate = Branch(9 if parents else 0, parents, 1 if parents else 0, 1)
        control = Branch(8 if parents else 0, parents, 2 if parents else 0, 1)
        rows.append(Session(day, 10, 10, candidate, control, control, FLAT))
    return trial, tuple(rows)


def evaluate(plan, rows, gates=GATES):
    registry = Registry()
    registration = registry.register(plan)
    verdict = registry.evaluate(plan.trial_id, rows, passed_gates=gates)
    assert registration == verdict.registration
    return verdict


@pytest.mark.parametrize(("count", "trades", "eligible"), [(29, 100, False), (30, 99, False), (30, 100, True)])
def test_sample_boundaries_and_reproducible_whole_session_draws(count, trades, eligible):
    trial, rows = fixture(count, trades)
    result = evaluate(trial, rows)
    assert (result.sessions, result.trades) == (count, trades)
    assert result.eligible is eligible
    assert result == evaluate(trial, tuple(reversed(rows)))
    assert result.mean_session_r == .09
    assert [b.lower for b in result.bounds] == [1, 1, 9]
    if eligible:
        offline = evaluate(trial, rows, ())
        assert offline.research_met and not offline.eligible and "RELEASE_GATES" in offline.reasons


@pytest.mark.parametrize("objective", ["exposure", "return"])
def test_halved_holds_do_not_buy_release_with_a_one_cent_sacrifice(objective):
    trial, rows = fixture()
    rows = tuple(replace(r, candidate=replace(r.candidate, net_cents=7)) for r in rows)
    plan = replace(trial, objective=objective, min_reduction=1, max_sacrifice_cents=1)
    result = evaluate(plan, rows)
    assert result.research_met == (objective == "exposure")
    assert not result.eligible and "NONPOSITIVE_LOWER_BOUND" in result.reasons
    if objective == "exposure":
        assert result.bounds[-1].lower == 1 and result.bounds[0].lower == -1
        assert not evaluate(replace(plan, max_sacrifice_cents=0), rows).research_met
        assert not evaluate(replace(plan, min_reduction=None), rows).research_met


def test_zero_bound_and_uncertain_positive_mean_cannot_pass():
    trial, rows = fixture()
    equal = tuple(replace(r, incumbent=r.candidate) for r in rows)
    result = evaluate(trial, equal)
    assert result.bounds[1].lower == 0 and not result.eligible
    downside = replace(rows[0], candidate=replace(rows[0].candidate, net_cents=-15))
    result = evaluate(trial, (downside, *rows[1:]))
    assert result.bounds[0].mean > 0 > result.bounds[0].lower
    assert not result.research_met
    positive = evaluate(replace(trial, family_size=2, abandoned=("discarded",)), rows)
    assert positive.eligible
    assert not evaluate(replace(trial, family_size=1000), rows).eligible


def test_distinct_parent_count_and_zero_trade_sessions():
    trial, rows = fixture(31, 101)
    siblings = replace(rows[0], candidate=replace(rows[0].candidate, settled=("same",)*100))
    result = evaluate(trial, (siblings, *rows[1:]))
    assert result.days[0].trades == 1 and result.trades == 98
    quiet = replace(rows[0], candidate=FLAT, gap=FLAT, incumbent=FLAT)
    result = evaluate(trial, (quiet, *rows[1:]))
    assert result.sessions == 31 and result.days[0].candidate_cents == result.days[0].trades == 0
    assert result.bounds[0].mean == pytest.approx(30/31)


@pytest.mark.parametrize("damage", [
    lambda r: replace(r, assessed=9),
    lambda r: replace(r, candidate=replace(r.candidate, net_cents=None)),
    lambda r: replace(r, incumbent=replace(r.incumbent, complete=False)),
    lambda r: replace(r, gap=None),
    lambda r: replace(r, flat=r.candidate),
])
def test_unknown_settlements_and_failed_controls_block_even_with_surplus_sessions(damage):
    trial, rows = fixture(31, 120)
    result = evaluate(trial, (damage(rows[0]), *rows[1:]))
    assert result.sessions == 30 and result.trades >= 100
    assert result.days[0].exclusion and not result.research_met and not result.eligible


def test_operational_stress_does_not_erase_interrupted_cash():
    trial, rows = fixture(31, 120)
    fault = replace(rows[0], candidate=replace(rows[0].candidate, interrupted=True, net_cents=-250))
    result = evaluate(trial, (fault, *rows[1:]))
    assert result.sessions == 30 and result.days[0].exclusion == "INTERRUPTED"
    assert result.days[0].candidate_cents == -250 and result.worst_loss_cents == 250
    assert result.mean_session_r == .09 and "RISK_LIMIT" in result.reasons
    missing = evaluate(trial, rows[1:])
    assert missing.days[0].exclusion == "MISSING_SESSION" and not missing.eligible
    assert not evaluate(replace(trial, drawdown_limit_cents=0), rows).eligible


def test_trial_frozen_once_with_embargo_and_revision_revocation():
    trial, rows = fixture()
    with pytest.raises(ValueError, match="embargo"):
        replace(trial, fit_through="2019-12-30")
    trial = replace(trial, fit_through="2019-12-29")
    lineage = Lineage()
    lineage.add(Artifact("frozen", "snapshot", sealed=True))
    registry = Registry(lineage)
    registry.register(trial, sources=("frozen",))
    assert not lineage.allowed(("cohort",), "fit")
    with pytest.raises(FrozenInstanceError):
        trial.objective = "exposure"
    assert registry.evaluate("study", rows, passed_gates=GATES).eligible
    with pytest.raises(ValueError, match="consumed"):
        registry.evaluate("study", rows)
    with pytest.raises(ValueError, match="reserved"):
        registry.register(replace(trial, trial_id="another", source_manifest="other"))
    lineage.correct("frozen")
    revoked = registry.verdict("study")
    assert not revoked.eligible and "REVOKED" in revoked.reasons
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(trial, (*rows, rows[0]))


def test_sealed_ancestry_blocks_direct_and_indirect_learning_and_prompt_reuse():
    tree = Lineage()
    tree.add(Artifact("clean", "snapshot", disclose=True))
    tree.add(Artifact("label", "label", sealed=True, disclose=True))
    payload = b"registered bytes"
    assert not tree.authorize_prompt(("clean",), payload)
    tree.register_prompt(("clean",), payload)
    assert tree.authorize_prompt(("clean",), payload)
    assert not tree.authorize_prompt(("clean",), b"changed")
    previous = "label"
    for kind in ("journal", "summary", "prompt", "embedding", "model"):
        tree.add(Artifact(kind, kind, ("clean", previous), disclose=True))
        assert tree.allowed((kind,), "evaluation")
        for purpose in ("proposal", "fit", "prompt", "release"):
            assert not tree.allowed((kind,), purpose)
        with pytest.raises(ValueError):
            tree.register_prompt((kind,), payload)
        assert not tree.authorize_prompt((kind,), payload)
        previous = kind
    assert not tree.authorize_prompt(("missing",), payload)
    with pytest.raises(ValueError):
        tree.add(Artifact("untrusted", "prompt", ("missing",)))
    with pytest.raises(ValueError):
        tree.add(Artifact("orphan", "summary", disclose=True))
    tree.correct("clean")
    assert not tree.authorize_prompt(("clean",), payload)
    assert not tree.allowed(("model",), "evaluation")


def test_explicit_holdout_cannot_be_registered_unsealed_or_disclosed_by_descendants():
    graph = Lineage()
    graph.add(Artifact("public", "snapshot", disclose=True))
    for parents in ((), ("public",)):
        with pytest.raises(ValueError, match="sealed"):
            graph.add(Artifact("hidden", "holdout", parents=parents, disclose=True))
    assert not graph.allowed(("hidden",), "fit")
    graph.add(Artifact("hidden", "holdout", sealed=True, disclose=True))
    graph.add(Artifact("journal", "journal", parents=("hidden",), disclose=True))
    graph.add(Artifact("summary", "summary", parents=("journal", "public"), disclose=True))
    for key in ("hidden", "journal", "summary"):
        assert graph.allowed((key,), "evaluation")
        for purpose in ("fit", "proposal", "release", "prompt"):
            assert not graph.allowed((key,), purpose)
        with pytest.raises(ValueError, match="denied"):
            graph.register_prompt((key,), b"withheld")


def test_earlier_loss_and_intraday_recovery_can_breach_cumulative_drawdown():
    trial, rows = fixture()
    trial = replace(trial, drawdown_limit_cents=150)
    rows = tuple(replace(r, candidate=replace(r.candidate, net_cents=-100 if i == 0 else 100,
                                              drawdown_cents=100 if i < 2 else 1))
                 for i, r in enumerate(rows))
    result = evaluate(trial, rows)
    assert result.worst_drawdown_cents == 200
    assert not result.eligible and "RISK_LIMIT" in result.reasons
    assert evaluate(replace(trial, drawdown_limit_cents=200), rows).eligible


def test_holdout_ancestry_must_be_sealed_before_registration():
    plan, _ = fixture()
    graph = Lineage()
    graph.add(Artifact("train", "label", disclose=True))
    graph.add(Artifact("sealed-child", "summary", ("train",), sealed=True))
    graph.add(Artifact("held", "snapshot", sealed=True))
    registry = Registry(graph)
    for sources in (("train",), ("sealed-child",), ("held", "train")):
        with pytest.raises(ValueError, match="sealed"):
            registry.register(plan, sources=sources)
    registry.register(plan, sources=("held",))


@pytest.mark.parametrize("consume", [True, False])
def test_neither_changed_calendar_nor_new_descendant_reopens_holdout(consume):
    plan, rows = fixture()
    graph = Lineage()
    graph.add(Artifact("held", "label", sealed=True))
    graph.add(Artifact("summary", "summary", ("held",)))
    book = Registry(graph)
    book.register(plan, sources=("summary",))
    if consume:
        book.evaluate(plan.trial_id, rows)
    graph.add(Artifact("new", "model", ("held",)))
    future = replace(plan, trial_id="next", source_manifest="new-cohort", calendar=("2030-01-01",))
    for origin in ("held", "summary", "cohort", "new"):
        with pytest.raises(ValueError, match="reserved"):
            book.register(future, sources=(origin,))
    with pytest.raises(ValueError, match="reserved"):
        Registry(graph).register(future, sources=("new",))


def test_interrupted_days_still_compound_in_economic_drawdown():
    plan, rows = fixture(32, 120)
    stress = tuple(replace(r, interrupted=True, candidate=replace(r.candidate, net_cents=-125, drawdown_cents=125))
                   for r in rows[:2])
    result = evaluate(replace(plan, drawdown_limit_cents=200), (*stress, *rows[2:]))
    assert result.sessions == 30 and result.mean_session_r == .09
    # The next session could still dip one cent before recovering.
    assert result.worst_drawdown_cents == 251 and not result.eligible and "RISK_LIMIT" in result.reasons


def test_intraday_high_can_precede_later_interrupted_trough():
    plan, rows = fixture(31, 120)
    first = replace(rows[0], candidate=replace(rows[0].candidate, net_cents=10, drawdown_cents=95))
    second = replace(rows[1], interrupted=True, candidate=replace(rows[1].candidate, net_cents=0, drawdown_cents=90))
    result = evaluate(replace(plan, drawdown_limit_cents=180), (first, second, *rows[2:]))
    assert result.worst_drawdown_cents == 185 and "RISK_LIMIT" in result.reasons
    assert result.sessions == 30 and not result.eligible


@pytest.mark.parametrize("name", ["candidate", "gap", "incumbent"])
def test_inconsistent_daily_decline_cannot_certify_drawdown(name):
    plan, rows = fixture(31, 120)
    evidence = replace(getattr(rows[1], name), net_cents=-12, drawdown_cents=1)
    fault = replace(rows[1], interrupted=True, **{name: evidence})
    result = evaluate(plan, (rows[0], fault, *rows[2:]))
    assert not result.eligible and "UNVERIFIED_DRAWDOWN" in result.reasons
    if name == "candidate":
        assert result.worst_drawdown_cents is None


def test_missing_session_never_bridges_the_drawdown_path():
    plan, rows = fixture(31, 120)
    missing = evaluate(plan, rows[1:])
    assert missing.worst_drawdown_cents is None and not missing.eligible


def test_distinct_parent_union_cannot_exceed_assessments_or_settle_without_holds():
    plan, rows = fixture()
    inflated = tuple(replace(r, expected=1, assessed=1) for r in rows)
    result = evaluate(plan, inflated)
    assert not result.eligible and "COVERAGE" in result.reasons
    first = rows[0]
    size = len(first.candidate.settled)
    unpaired = replace(first, expected=size, assessed=size, incumbent=replace(first.incumbent, settled=("extra",)))
    assert unpaired.exclusion(plan) == "COVERAGE"
    assert replace(first, candidate=replace(first.candidate, peak_holds=0)).exclusion(plan) == "UNRESOLVED"


def test_chronological_bridge_charges_compute_and_retains_missing_or_interrupted_state():
    row = Result("p", 1, "settled", "TARGET", 10, "simulated")
    report = Report((row,), (), 1010, 1, 2, None, True)
    review = attribution.ReviewEvidence("p", "PASS", 10, 20, 3)
    branch = attribution.Branch("trend", report, (review,))
    assert Branch.from_attribution(branch) == Branch(7, ("p",), 1, 5, True, True)
    for missing in (
        replace(branch, reviews=()),
        replace(branch, reviews=(replace(review, compute_cents=None),)),
        replace(branch, report=replace(report, uncertainty=Uncertainty(Tick(3, 1), "DELIVERY"))),
        replace(branch, report=replace(report, results=(replace(row, status="unknown", net_cents=None),))),
    ):
        value = Branch.from_attribution(missing)
        assert not value.complete and value.net_cents is None and value.interrupted
