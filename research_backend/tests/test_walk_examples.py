"""Regression fixtures for the synthetic walk-forward lesson cards."""
from collections import Counter
from datetime import date

import pytest

from research_backend.app import walk_examples as examples, walk_forward
from research_backend.app.markets.contracts import digest


@pytest.mark.parametrize("case,verdict,reason", [
    ("PASS","PASS","PASSED"), ("STRESS","FAIL","STRESS_FAILED"),
    ("DRIFT","FAIL","DRIFT"), ("REPEATED","FAIL","DUPLICATE_PARENT"),
    ("LATE","FAIL","LATE_SOURCE"), ("UNKNOWN","UNKNOWN","UNRESOLVED_PAIRS")])
def test_named_example_uses_the_frozen_gates_and_explains_exactly_one_problem(case,verdict,reason):
    item = examples.build(case)
    report = item["report"]
    assert item["mode"] == "SYNTHETIC"
    assert item["order_authority"] is item["promotion_authority"] is False
    assert report["order_authority"] is report["promotion_authority"] is False
    assert (report["verdict"], report["reason"]) == (verdict,reason)
    assert report["reasons"] == ([] if case=="PASS" else [reason])
    assert item == examples.build(case)
    assert len(item["digest"]) == 64 and int(item["digest"],16) > 0


def test_example_has_mixed_winners_and_losers_and_a_fixed_paired_trade_subset():
    rows = examples.sample()
    assert len(rows) == len({p["parent"] for p in rows}) == 160
    sessions = Counter(p["session"] for p in rows)
    assert len(sessions) == 40 and set(sessions.values()) == {4}
    assert all(name.startswith("NSE:") and date.fromisoformat(name[4:]).weekday()<5 for name in sessions)
    assert all(p["known_ms"] <= p["decision_ms"] < p["deadline_ms"] <= p["recorded_ms"] < examples.AS_OF_MS
               for p in rows)
    assert all(left["recorded_ms"] < right["decision_ms"] for left,right in zip(rows,rows[1:]))
    assert all(p["net_bps"] == (p["baseline_bps"] if p["traded"] else 0) for p in rows)
    assert {(p["traded"],p["baseline_bps"]>0) for p in rows} == {
        (True,True),(True,False),(False,True),(False,False)}
    good = examples.build("PASS")
    assert good["report"] == walk_forward.validate(rows,as_of_ms=examples.AS_OF_MS)
    assert good["digest"] == digest(["SYNTHETIC","PASS",rows,walk_forward.policy(),good["report"]])
    assert good["report"]["overall"]["no_trade_bps"] == 2500
    assert good["report"]["overall"]["improvement_bps"] == 787
    rows[0]["parent"] = "bad"
    assert examples.sample()[0]["parent"] != "bad"


def test_negative_cases_do_not_rewrite_development_or_present_missing_as_no_action():
    good = examples.build("PASS")["report"]
    drift = examples.build("DRIFT")["report"]
    assert drift["drift"] and drift["development"] == good["development"] and drift["windows"] == good["windows"]
    assert 0 < 2*drift["holdout"]["improvement_bps"] < good["holdout"]["improvement_bps"]
    stress = examples.build("STRESS")["report"]
    assert stress["lower_bps"] == good["lower_bps"] > 0
    assert stress["overall"]["stress_improvement_bps"] < 0 < stress["overall"]["stress_bps"]
    unknown = examples.build("UNKNOWN")["report"]
    assert unknown["unknown"] == 1 and unknown["overall"]["resolved"] == 127
    assert unknown["lower_bps"] is None


def test_arbitrary_input_cannot_override_the_teaching_scenario():
    for case in ("pass", "LIVE", None, {"trials":1}, True):
        with pytest.raises(ValueError,match="Unknown walk-forward example"):
            examples.build(case)
