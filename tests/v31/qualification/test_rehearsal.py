"""Fabricated matched sessions. No operational data or strategy selection."""

from dataclasses import replace

import pytest

from research_backend.app.replay.qualification import GATES, Artifact, Branch, Registry, Session, Trial
from research_backend.app.replay.qualification.rehearsal import Design, Pair, Study, exit_bid, quiet_request

DAY = "2020-01-02"
TRIAL = Trial("trial", "single", (DAY,), "manifest", 109, 218, 218)
REF = dict(
    cohort="fixed",
    clock="utc",
    fees="unchanged",
    timing="fixed",
    risk="fixed",
    size="same",
    attempts="same",
    threshold="same",
    priority="fixed",
    reference="control",
    quiet_ms="off",
)
DESIGN = Design(
    TRIAL,
    "synthetic",
    ("sealed",),
    ("quiet", "volatile"),
    tuple(REF.items()),
    tuple(dict(REF, quiet_ms="5000").items()),
    1,
    30,
    5,
    "short diagnostic",
    "discard",
)
PAIR = Pair("p", "issuer", DAY, "quiet", 2, 5, 8000, 5000, 0, 0, False, False, False)
BASE = Branch(2, ("p",), 1, 1)
ROW = Session(DAY, 1, 1, Branch(5, ("p",), 1, 1), BASE, BASE, Branch(0, (), 0, 0))


def setup():
    registry = Registry()
    registry.lineage.add(Artifact("sealed", "snapshot", sealed=True))
    return Study(registry)


def test_winner_remains_on_hold():
    study = setup()
    pin = study.register(DESIGN)
    with pytest.raises(ValueError, match="consumed"):
        study.registry.evaluate("trial", (ROW,), passed_gates=GATES)
    with pytest.raises(ValueError, match="active"):
        Study(study.registry).register(DESIGN)
    result = study.evaluate(pin, (PAIR,), (ROW,))
    assert result["status"] == "HOLD" and result["session_deltas"] == {DAY: 3}
    assert {"SESSION_COUNT", "TRADE_COUNT", "FEASIBILITY", "REGIMES", "TAIL_COVERAGE"} <= set(result["reasons"])
    assert result["evidence"]["trades"] == 1
    with pytest.raises(ValueError, match="consumed"):
        study.evaluate(pin, (PAIR,), (ROW,))


@pytest.mark.parametrize("outcome", ["duplicate", "no_change", "blocked", "unsafe", "delay", "missing"])
def test_one_use_even_after_rejection(outcome):
    study = setup()
    pin = study.register(DESIGN)
    if outcome == "duplicate":
        with pytest.raises(ValueError, match="copied"):
            study.evaluate(pin, (PAIR, PAIR), (ROW,))
    else:
        pair = replace(
            PAIR,
            variant_request=8000 if outcome == "no_change" else 5000,
            blocked=outcome == "blocked",
            unsafe=outcome == "unsafe",
            protection_delay_ms=int(outcome == "delay"),
            variant=None if outcome == "missing" else 5,
        )
        result = study.evaluate(pin, (pair,), (ROW,))
        assert result["evidence"] is None and result["status"] == "HOLD"
        if outcome == "no_change":
            assert "NO_INCREMENTAL_EVIDENCE" in result["reasons"]
    with pytest.raises(ValueError, match="consumed"):
        study.registry.evaluate("trial", (ROW,))


def test_coverage_separate_from_fx_and_two_variables_denied():
    study = setup()
    with pytest.raises(ValueError, match="one variable"):
        study.register(replace(DESIGN, variant=tuple(dict(REF, quiet_ms="5000", fees="other").items())))
    d = replace(DESIGN, variant=tuple(dict(REF, cohort="second").items()))
    pin = study.register(d)
    report = study.evaluate(pin, (replace(PAIR, blocked=True, affordable=False, baseline=0, variant=0),))
    assert report["opportunities"] == report["blocked"] == 1
    assert report["affordable_issuers"] == 0 and "INDIA_DESCRIPTIVE_ONLY" in report["reasons"]


def test_held_tick_contact_and_protection_priority():
    first = (100, True, 100, False)
    assert quiet_request([first, (5100, True, 100, False)]) == ("QUIET", 5100)
    assert quiet_request([first, (5100, True, 5100, False)]) == ("UNCHANGED", None)
    assert quiet_request([first, (5100, False, None, False)]) == ("CONTACT_LOSS", 5100)
    assert quiet_request([first, (5100, False, None, True)]) == ("EXISTING_PROTECTION", 5100)


def test_stop_requires_later_bid_with_due_fallback():
    assert exit_bid([(10, 12, 90), (12, 12, 89)], 20, stop=90) == (12, None, None)
    assert exit_bid([(10, 12, 90), (13, 15, 87)], 20, stop=90) == (12, 13, 87)
    assert exit_bid([(19, 21, 90), (20, 22, 89)], 20, stop=90) == (20, 20, 89)
    with pytest.raises(ValueError, match="order"):
        exit_bid([(11, 12, 100), (10, 15, 80)], 20, stop=90)


@pytest.mark.parametrize("blocked", [True, False])
def test_only_changed_requests_on_matched_settlements_count(blocked):
    study = setup()
    pin = study.register(DESIGN)
    unchanged = replace(PAIR, variant_request=PAIR.baseline_request)
    abstention = replace(PAIR, parent="other", blocked=blocked, baseline=0, variant=0)
    row = replace(ROW, expected=2, assessed=2)
    result = study.evaluate(pin, (unchanged, abstention), (row,))
    assert result["reported_request_changes"] == 0
    assert {"NO_INCREMENTAL_EVIDENCE", "UNMATCHED_PATH"} <= set(result["reasons"])
    assert result["evidence"] is None and result["status"] == "HOLD"


def test_interrupted_session_cannot_supply_incremental_evidence():
    study = setup()
    result = study.evaluate(study.register(DESIGN), (PAIR,), (replace(ROW, interrupted=True),))
    assert result["reported_request_changes"] == 0
    assert "NO_INCREMENTAL_EVIDENCE" in result["reasons"] and result["evidence"] is None


def test_count_only_matched_changes_in_mixed_session():
    study = setup()
    abstention = replace(PAIR, parent="other", baseline=0, variant=0)
    result = study.evaluate(study.register(DESIGN), (PAIR, abstention), (replace(ROW, expected=2, assessed=2),))
    assert result["reported_request_changes"] == result["evidence"]["trades"] == 1


def test_unknown_request_is_not_a_timing_change():
    study = setup()
    result = study.evaluate(study.register(DESIGN), (replace(PAIR, baseline_request=None),), (ROW,))
    assert result["reported_request_changes"] == 0 and result["evidence"] is None
