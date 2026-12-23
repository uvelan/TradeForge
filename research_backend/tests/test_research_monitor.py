"""Stationary controls and deterministic changes on a synthetic opportunity panel."""

from datetime import date

import pytest
from fastapi import HTTPException

from research_backend.app.markets.research_monitor import Policy, compare, monitor, review


def rows(values):
    return [dict(id=str(i), kind="PRICED", net_paise=v) if type(v) is int else dict(id=str(i), kind=v)
            for i, v in enumerate(values)]


def test_stationary_false_alarm_count_and_injected_decline():
    policy = Policy(window=20, persistence=3, cooldown=20, decline_paise=100)
    stable = monitor(rows([120, -120] * 500), policy)
    assert stable["priced"] == 1000 and stable["alerts"] == []
    assert stable["status"] == "MONITORING" and not stable["pause_requested"]
    injected = monitor(rows([120, -120] * 20 + [-200] * 80), policy)
    assert injected["pause_requested"] and not injected["order_authority"]
    assert injected["policy_id"] == stable["policy_id"]
    assert 50 <= injected["alerts"][0]["priced"] <= 53


def test_minimum_persistence_and_cooldown_are_preregistered_in_priced_units():
    policy = Policy(window=2, persistence=2, cooldown=3, decline_paise=50)
    assert monitor(rows([0, 0, -50]), policy)["status"] == "INSUFFICIENT"
    assert monitor(rows([0, 0, -50, -50]), policy)["alerts"] == []
    report = monitor(rows([0, 0] + [-50] * 8), policy)
    assert [a["priced"] for a in report["alerts"]] == [5, 10]
    assert report["alerts"][0]["recent_sum_paise"] == -100
    assert monitor(rows([0, 0, -50, -50, 0, -50, -50]), policy)["alerts"] == []


def test_failures_do_not_invent_returns_or_disappear_into_rejections():
    missing = ["RULE_REJECTION", "OPERATIONAL_MISS", "UNPRICED", "FILL_FAILURE"]
    panel = rows([0, *missing])
    report = monitor(panel)
    assert report["priced"] == 1
    assert report["counts"] == {k: 1 for k in ["PRICED", *missing]}
    with pytest.raises(ValueError):
        monitor([dict(panel[2], net_paise=0)])
    with pytest.raises(HTTPException):
        monitor(panel + [panel[0]])


def test_same_attempt_budget_never_backfills_unknown_results():
    options = {"first": rows(["UNPRICED", 200]), "second": rows(["RULE_REJECTION", -40])}
    result = compare(options, budget=1)["alternatives"]
    assert result["first"] == {"selected": ["0"], "net_paise": None, "priced": 0}
    assert result["second"] == {"selected": ["1"], "net_paise": -40, "priced": 1}
    with pytest.raises(HTTPException):
        compare(dict(options, reversed=list(reversed(options["first"]))), budget=1)


def test_human_pause_and_reversal_are_advisory_for_a_later_session():
    report = monitor(rows([0] * 20 + [-100] * 22))
    day, following, later = date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)
    decision = dict(reviewer="researcher", session=day, action="PAUSE")
    with pytest.raises(HTTPException):
        review(report, **decision, next_session=day)
    pause = review(report, **decision, next_session=following)
    reverse = dict(reviewer="researcher", action="REVERSE", session=following, next_session=later)
    resume = review(report, **reverse, previous=pause)
    assert pause["paused"] and not resume["paused"] and resume["previous"] == pause["id"]
    assert resume["active_positions_unchanged"] and resume["movement_filter_unchanged"]
    assert not resume["order_authority"]
    with pytest.raises(HTTPException):
        review(report, **reverse, previous=dict(pause, paused=False))
