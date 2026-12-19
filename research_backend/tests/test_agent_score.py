"""Deterministic shadow evidence only. No account, worker, service or provider fixtures."""

from copy import deepcopy
from datetime import datetime, timedelta
from itertools import permutations
import json
from random import Random

import pytest

from research_backend.app.agent_score import MAX_BPS, MAX_POINTS, score


def ms(value):
    return int(datetime.fromisoformat(value).timestamp()*1000)


BASE = datetime.fromisoformat("2025-01-06T10:00:00+05:30")
AT = ms("2028-01-01T00:00:00Z")


def point(i, value=600, *, group=4, **edits):
    d, j = divmod(i, group)
    instant = BASE + timedelta(days=d+2*(d//5), minutes=10*j)
    decision = int(instant.timestamp()*1000)
    data = dict(parent=f"{i:064x}", session="NSE:"+instant.date().isoformat(), decision_ms=decision,
                deadline_ms=decision+330000, recorded_ms=decision+330001, net_bps=value,
                baseline_bps=400, traded=value is not None)
    return dict(data, **edits)


def measure(rows):
    return score(rows, at_ms=AT)


def test_qualified_threshold_does_not_release_any_authority():
    rows = [point(i, 110) for i in range(120)]
    result = measure(rows)
    assert result["sessions"] == 30 and result["resolved"] == 120
    assert result["score_bps"] == result["min_advantage_bps"] == 100
    assert result["reason"] == "QUALIFIED"
    assert result["order_authority"] is result["promotion_authority"] is False
    assert result["expectancy_bps"] == result["lower_bps"] == 110
    assert result["uncertainty_bps"] == result["drawdown_bps"] == 0
    assert result["baseline_bps"] == 400 and result["improvement_bps"] == -290
    assert result["turnover_bps"] == 10000 and result["turnover_penalty_bps"] == 10
    rows[-1]["net_bps"] -= 1
    assert measure(rows)["reason"] == "NO_ADVANTAGE"


def test_negative_returns_and_explicit_no_action_are_distinct_from_unknown():
    results = measure([point(i, -500) for i in range(120)])
    assert results["reason"] == "NO_ADVANTAGE" and results["score_bps"] == -1010
    assert results["drawdown_bps"] == 60000 and results["drawdown_penalty_bps"] == 500
    neutral = measure([point(i, 0, traded=False) for i in range(120)])
    assert neutral["score_bps"] == neutral["turnover_bps"] == neutral["expectancy_bps"] == 0
    assert neutral["reason"] == "NO_ADVANTAGE"
    unknown = measure([point(i, None) for i in range(120)])
    assert unknown["reason"] == "TOO_MANY_UNKNOWN" and unknown["resolved"] == 0
    assert unknown["score_bps"] is unknown["baseline_bps"] is unknown["expectancy_bps"] is None
    empty = measure([])
    assert empty["unknown_bps"] is empty["turnover_bps"] is empty["drawdown_bps"] is None


def test_drawdown_is_peak_to_trough_not_all_negative_results_added():
    rows = [point(i, n) for i,n in enumerate([1000, -700, -200, 1200, -1000, 400])]
    result = measure(rows)
    assert result["drawdown_bps"] == 1000 and result["drawdown_penalty_bps"] == 167
    assert result["expectancy_bps"] == 116
    assert result["score_bps"] is None


def test_same_observations_clustered_by_session_change_uncertainty():
    clustered = measure([point(i, 3000 if i<4 else 1000) for i in range(8)])
    alternating = measure([point(i, 3000 if i%2 else 1000) for i in range(8)])
    assert clustered["expectancy_bps"] == alternating["expectancy_bps"] == 2000
    assert clustered["uncertainty_bps"] == 2000 and alternating["uncertainty_bps"] == 0
    assert clustered["lower_bps"] == 0
    unbalanced = measure([point(0, 0, traded=False), point(4, 1000), point(5, 1000)])
    assert unbalanced["expectancy_bps"] == 666
    assert unbalanced["uncertainty_bps"] == 889 and unbalanced["lower_bps"] == -223
    assert unbalanced["turnover_bps"] == 6667 and unbalanced["turnover_penalty_bps"] == 7
    one_session = measure([point(0), point(1)])
    assert one_session["uncertainty_bps"] is one_session["lower_bps"] is None


def test_unknown_cap_is_exact_and_requires_paired_coverage():
    rows = [point(i) for i in range(120)]
    for i in range(0,120,10):
        rows[i]["baseline_bps"] = None
    result = measure(rows)
    assert result["unknown"] == 12 and result["unknown_bps"] == 1000
    assert result["resolved"] == 108 and result["sessions"] == 30 and result["reason"] == "QUALIFIED"
    rows[1] = point(1, None)
    result = measure(rows)
    assert result["unknown_bps"] == 1084 and result["score_bps"] is None
    assert result["reason"] == "TOO_MANY_UNKNOWN"


def test_sample_and_session_gates_independent():
    assert measure([point(i, group=3) for i in range(99)])["reason"] == "INSUFFICIENT_EVIDENCE"
    assert measure([point(i, group=3) for i in range(100)])["reason"] == "QUALIFIED"
    assert measure([point(i, group=5) for i in range(120)])["reason"] == "INSUFFICIENT_SESSIONS"


def test_touching_intervals_and_overlaps_are_purged_before_reading_any_results():
    first = point(0, None)
    # The earliest retained opportunity owns the entire horizon even if its result is missing.
    same = dict(first, parent="a"*64, net_bps=500000, traded=True)
    touch = dict(point(1), decision_ms=first["deadline_ms"])
    next_free = point(2, -20, decision_ms=first["deadline_ms"]+1)
    for rows in permutations([first, same, touch, next_free]):
        result = measure(list(rows))
        assert (result["purged"], result["unknown"], result["resolved"]) == (2, 1, 1)
        assert result["expectancy_bps"] == -20 and result["score_bps"] is None


def test_shuffled_publications_change_neither_score_nor_input_records():
    rows = [point(i, (i%7-1)*500, recorded_ms=AT-i-1) for i in range(120)]
    saved = deepcopy(rows)
    result = measure(rows)
    assert saved == rows
    Random(18).shuffle(rows)
    assert json.dumps(result) == json.dumps(measure(rows))
    assert measure(rows+[rows[0]])["reason"] == "DUPLICATE_PARENT"
    assert measure(rows+[dict(rows[0], net_bps=-2)])["reason"] == "DUPLICATE_PARENT"


def test_latest_cut_ignores_backfilled_unresolved_and_overlapping_results():
    rows = [point(i) for i in range(120)]
    rows[0]["recorded_ms"] = AT-1
    expected = rows[-1]
    overlap = dict(point(120), decision_ms=expected["deadline_ms"], session=expected["session"])
    unknown = point(124, None)
    result = measure([unknown, overlap, *rows])
    assert result["purged"] == result["unknown"] == 1
    assert result["latest_decision_ms"] == expected["decision_ms"]
    assert result["latest_deadline_ms"] == expected["deadline_ms"]
    assert measure([unknown])["latest_decision_ms"] is None
    assert measure([])["latest_deadline_ms"] is None


@pytest.mark.parametrize("field", ["same_ms", "future", "record_before_close", "reversed", "empty_fill"])
def test_nonhistorical_or_inconsistent_point_invalidates_batch_even_if_it_would_be_purged(field):
    rows = [point(i) for i in range(120)]
    p = dict(rows[0], parent="f"*64)
    if field == "same_ms":
        p["recorded_ms"] = AT
    elif field == "future":
        p["recorded_ms"] = AT+1
    elif field == "record_before_close":
        p["recorded_ms"] = p["deadline_ms"]-1
    elif field == "reversed":
        p["deadline_ms"] = p["decision_ms"]-1
    else:
        p["deadline_ms"] = p["decision_ms"]
    result = measure(rows+[p])
    assert result["reason"] == "NOT_HISTORICAL"
    assert result["score_bps"] is result["expectancy_bps"] is None


def test_no_window_is_allowed_only_for_unknown_or_empty_pair():
    p = point(0, None, baseline_bps=None)
    p["deadline_ms"] = p["decision_ms"]
    assert measure([p])["unknown"] == 1
    assert measure([dict(p, net_bps=0, baseline_bps=0)])["resolved"] == 1
    assert measure([dict(p, baseline_bps=1)])["reason"] == "NOT_HISTORICAL"


def test_real_session_clock_and_venue_guard():
    # Sunday, during US daylight time, after the New York 17:00 rollover.
    stamp = ms("2025-03-09T21:01:00Z")
    p = point(1, decision_ms=stamp, deadline_ms=stamp+60, recorded_ms=stamp+100, session="FX:2025-03-09")
    assert measure([p])["sessions"] == 1
    with pytest.raises(ValueError):
        measure([dict(p, session="FX:2025-03-08")])
    with pytest.raises(ValueError):
        measure([point(0), p])


@pytest.mark.parametrize("changes", [
    dict(parent="f"), dict(net_bps=True), dict(net_bps=1.1), dict(net_bps=MAX_BPS+1),
    dict(baseline_bps=-MAX_BPS-1), dict(traded=False), dict(traded=1),
    dict(decision_ms=False), dict(deadline_ms=-1), dict(session="NSE:2025-01-07"), dict(extra=0),
])
def test_bad_inputs_fail_without_exposing_partial_estimates(changes):
    with pytest.raises(ValueError):
        measure([dict(point(0), **changes)])


def test_integer_stress_and_resource_budget():
    rows = [point(i, MAX_BPS if i%2 else -MAX_BPS) for i in range(MAX_POINTS)]
    result = measure(rows)
    assert result["resolved"] == MAX_POINTS and result["drawdown_bps"] == MAX_BPS
    assert all(not isinstance(v, float) for v in result.values())
    with pytest.raises(ValueError):
        measure(rows+[rows[0]])
    with pytest.raises(ValueError):
        score([], at_ms=True)
