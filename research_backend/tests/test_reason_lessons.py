"""Check the public receipt teaching inventory against source-specific examples."""
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_backend.app import reason_lessons as lessons


def inventory():
    path = Path(lessons.__file__).with_name("method_index.jsonl")
    with path.open(encoding="utf-8") as stream:
        sources = json.loads(next(stream))["sources"]
        return {row["id"]: dict(row, source_digest=sources[row["source"]])
                for row in map(json.loads, stream)
                if row["id"].startswith(("alert.", "guard.", "outcome."))}


def test_every_public_reason_has_a_matching_case_and_counterexample():
    rows = inventory()
    assert Counter(key.partition(".")[0] for key in rows) == dict(outcome=258, guard=66, alert=23)
    assert rows.keys() == lessons._CASES.keys()
    for key, row in rows.items():
        case = lessons.evidence(row)
        assert set(case) == {"meaning", "rule", "example", "near_miss"}
        assert len(set(case.values())) == 4, key
        assert all(text.strip() == text and text.endswith(".") and "://" not in text
                   for text in case.values()), key
        assert case["meaning"].rstrip(".") != row["label"].rstrip(".")
        # Neither labels nor settings supplied alongside an ID can inject prose.
        assert lessons.evidence(dict(row, label="untrusted", settings={"extra": "untrusted"})) == case
        case.clear()
        assert lessons.evidence(row)["example"]


def test_shared_codes_have_the_correct_producer_and_lifecycle():
    rows = inventory()

    def case(name):
        return lessons.evidence(rows["outcome."+name])

    assert "five-bar window" in case("markets.portfolio.warmup")["example"]
    assert "strategy window" in case("markets.forward.warmup")["example"]
    assert "99" in case("markets.studies.stop_gap")["example"]
    assert "entry" in case("midnight_execution.stop_before_fill")["example"]
    assert "1,000" in case("portfolio_engine.partial_target")["rule"]
    assert "rounded down" in case("markets.portfolio.half")["rule"]
    assert "zero" in case("strategy_definitions.invalid_expected_value")["example"]
    assert "10:06" in case("strategy_evaluator.trigger_requires_later_evidence")["near_miss"]
    assert "10:02" in case("strategy_evidence.reference_not_yet_available")["example"]
    assert "both" in case("midnight_policy.unknown_calendar")["rule"]
    assert "CLOSE" in lessons.evidence(rows["alert.event.forward.close"])["rule"]


def test_examples_preserve_inclusive_and_exclusive_edges():
    rows = inventory()
    for key, text in (
        ("alert.daily_crossing", "Starting exactly at 100"),
        ("alert.midpoint_gap", "exactly 1 pip"),
        ("guard.markets.tickets.price_is_more_than_0_5_from_the_quote", "0.5%"),
        ("guard.portfolio_risk.partial_exit_below_one_1_000_unit_step", "2,000"),
        ("outcome.midnight_normalized.volume_not_above_slot_median", "21"),
        ("outcome.markets.forward.clock", "two-second"),
    ):
        assert text in lessons.evidence(rows[key])["near_miss"]


@pytest.mark.parametrize("row", [{}, None, {"id": []}, {"id": "outcome.unlisted.target"},
                                  {"id": "alert.unknown"}, {"id": "guard.missing"}])
def test_unmapped_reason_cannot_borrow_a_similar_lesson(row):
    with pytest.raises(ValueError, match="^Missing reason lesson$"):
        lessons.evidence(row)


def test_forward_example_uses_the_actual_quote_clock():
    from research_backend.app.markets.forward import eligibility

    session = dict(started=0, deadline=120000, heartbeat=30000, state="RUNNING")
    def result(age):
        quote = dict(observed=30000-age, received=30000, quality="OBSERVED", bid=99, ask=101, last=100)
        return eligibility(dict(end=120000), {}, quote, 30000, session)

    assert result(11000) == "CLOCK"
    assert result(10000) == result(2000) == "ELIGIBLE"


def test_portfolio_volume_example_and_near_miss_follow_different_branches():
    from research_backend.app.markets.portfolio import signal

    rule = SimpleNamespace(window=5, volume_pct=100)
    prior = [[i*60000, 100, 100, 100, 100, 100] for i in range(5)]
    def reason(bars):
        trace = {}
        signal(rule, bars, trace=trace)
        return trace["reason"]

    assert reason(prior) == "WARMUP"
    assert reason(prior + [[300000, 100, 100, 100, 100, 80]]) == "VOLUME"
    assert reason(prior + [[300000, 100, 100, 100, 100, 100]]) == "SIDE_OR_VWAP"


def test_midnight_news_exclusion_includes_the_far_endpoint():
    from research_backend.app.midnight_policy import calendar_gate

    pair = ["EUR", "USD"]
    rows = [dict(currency=c, published=0, start=0, end=500) for c in pair]
    data = dict(events=[], coverage=rows[:1])
    assert calendar_gate(data, pair, 300, 1) == "UNKNOWN_CALENDAR"
    data.update(coverage=rows, events=[dict(currency="USD", published=1, impact="high", at=360)])
    assert calendar_gate(data, pair, 300, 1) == "NEWS_BLACKOUT"
    data["events"][0]["at"] = 420
    assert calendar_gate(data, pair, 300, 1) == "PASS"
