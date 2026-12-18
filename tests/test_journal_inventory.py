"""Backend discovery needs no Node install, database reads or browser in the Python CI job."""
from typing import get_args

import pytest

from research_backend.app import coach_lessons, indicator_engine, recording_watch, strategy_midnight
from research_backend.app.markets import portfolio, structure
from scripts.journal_inventory import EXAMPLES, backend, changes, inventory, topics


def test_catalog_matches_registered_methods_and_exposes_gaps():
    inputs = [*backend(), *topics()]
    report = inventory(inputs)
    assert inventory(reversed(inputs)) == report
    methods = {row["id"]: row for row in report["methods"]}

    def suffixes(prefix):
        return {name.removeprefix(prefix) for name in methods if name.startswith(prefix)}

    assert suffixes("indicator.") == {row["id"] for row in indicator_engine.catalog()}
    assert suffixes("coach.") == set(coach_lessons.COURSE)
    assert methods["drill.smt-swing-timing-v1"]["practice"] == "learning/lessons/smt-swing-timing-v1"
    for prefix, model, field in [
        ("midnight.", strategy_midnight.MidnightDefinition, "variant"),
        ("cash.signal.", portfolio.Rules, "signal"),
        ("cash.structure.pattern.", structure.Structure, "pattern"),
        ("watch.kind.", recording_watch.Rule, "kind"),
    ]:
        assert suffixes(prefix) == {k.lower() for k in get_args(model.model_fields[field].annotation)}
    assert "outcome.markets.portfolio.gate_data_missing" in methods
    assert "outcome.strategy_evaluator.producer_coverage_gap" in methods
    assert methods["indicator.fair_value_gap"]["examples"] == ["A"]
    assert methods["indicator.fair_value_gap"]["glossary"]["aliases"] == ["FVG"]
    assert all(row["status"] in {"missing", "partial"} and row["missing"] for row in methods.values())
    assert report["example_source"] == "SYNTHETIC_LEARNING_ONLY"


def test_new_feature_and_stale_rule_cannot_inherit_coverage():
    row = dict(id="new.test", label="New method", source="scripts/journal_examples.py", settings={})
    old = inventory([row], {}, {})
    assert old["methods"][0]["status"] == "missing"
    now = inventory([row | dict(settings={"period": 50}), row | dict(id="new.second")], {}, {})
    assert changes(old, now) == dict(added=["new.second"], changed=["new.test"], removed=[])
    assert changes(now, old)["removed"] == ["new.second"]
    with pytest.raises(ValueError, match="Duplicate"):
        inventory([row, row], {}, {})
    with pytest.raises(ValueError, match="Unknown example"):
        inventory([row], EXAMPLES, {})
    with pytest.raises(ValueError, match="Missing source"):
        inventory([row | dict(source="missing.py")], {}, {})


def test_synthetic_case_arithmetic_and_hindsight_boundaries():
    gap, cash, split, wait = (EXAMPLES[k] for k in "ABCD")
    assert gap["ohlc_points"][2][2] - gap["ohlc_points"][0][1] == 6 * gap["points_per_pip"]
    cost = gap["extra_cost_points"]
    risk = gap["entry_ask"] - gap["stop_bid"] + cost
    assert [(price - gap["entry_ask"] - cost) >= risk * gap["minimum_multiple"]
            for price in gap["targets_bid"]] == gap["expected_eligible"] == [False, True]
    assert sum(n * (price - cash["entry_paise"] - cash["cost_paise_per_share"])
               for n, price in cash["exits"]) == cash["expected_net_paise"] == 1550
    factor = split["split_factor"]
    assert split["price_paise"] % factor == split["earnings_paise"] % factor == 0
    assert split["price_paise"] // factor == split["expected_multiple"] * (split["earnings_paise"] // factor)
    assert len(wait["blockers"]) == 3 and wait["expected_action"] == "abstain"
    assert set(wait["reveal_after_commit"]) == {"missed winner", "avoided loss"}


def test_vwap_lesson_reclaims_only_after_a_cross():
    cash = EXAMPLES["B"]
    rules = portfolio.Rules(signal="VWAP", side="BUY", window=cash["window"],
                            volume_pct=cash["volume_pct"], capital=100000, risk=50,
                            daily_loss=150, stop=50, reward=2, slots=3, slip=5)
    bars = cash["bars"]
    assert len(bars) == rules.window + 1 == 6
    assert portfolio.signal(rules, bars[:-1]) == 0
    no_cross = [*bars[:-2], cash["no_cross_previous"], bars[-1]]
    for series, side, reason in [(bars, 1, "SIGNAL"), (no_cross, 0, "BASE_SIGNAL")]:
        assert all(b[0] == i * 60000 and b[3] <= min(b[1], b[4]) <= max(b[1], b[4]) <= b[2]
                   for i, b in enumerate(series))
        weighted = sum((b[2] + b[3] + b[4]) * b[5] for b in series[:-1])
        assert weighted == 3 * sum(b[5] for b in series[:-1]) * cash["expected_vwap_paise"]
        trace = {}
        assert portfolio.signal(rules, series, trace=trace) == side
        assert trace["reason"] == reason
