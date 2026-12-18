"""Only synthetic worker completions. No database or execution fixtures."""

from copy import deepcopy
from itertools import permutations
import json

import pytest

from research_backend.app.strategy_arbitration import decide


A, B, C, D = (x * 64 for x in "abcd")
FIRST, SECOND, THIRD = (x * 64 for x in "123")


def row(identity=A, version="FX_GAP_V1", definition=FIRST, priority=4, **fields):
    return dict(dict(identity=identity, version=version, definition=definition, priority=priority,
                     cutoff_ms=1_800_000_000_000, status="SIGNAL", side="BUY", reason=None), **fields)


def test_shuffled_workers_preserve_entire_report_and_capital_order():
    rows = [
        row(D, cutoff_ms=1_799_999_940_000, priority=99),
        row(A, priority=3),
        row(B, version="Z_TREND", priority=2),
        row(C, version="A_FIRST", priority=2),
        row(B, version="Z_BREAKOUT", definition=SECOND, priority=2),
        row(B, version="SMT", definition=THIRD, priority=0, status="NO_SIGNAL", side=None),
    ]
    original = deepcopy(rows)
    result = decide(rows)
    assert result["order_authority"] is False
    assert result["order"] == [D, B, C, A]
    assert result["decisions"][B]["winner"] == "Z_TREND"
    assert [r["disposition"] for r in result["decisions"][B]["members"]] == [
        "NO_SIGNAL", "SUPPRESSED", "WINNER"]
    expected = json.dumps(result)
    for shuffled in permutations(rows):
        assert json.dumps(decide(list(shuffled))) == expected
    assert rows == original


def test_repeated_delivery_and_aliases_never_supply_extra_votes():
    first = row(priority=8)
    competitor = row(version="BREAKOUT", definition=SECOND, priority=3)
    baseline = decide([first, competitor, row(B)])
    reordered = dict(reversed(list(first.items())))
    assert decide([reordered, competitor, first, first, row(B)]) == baseline
    alias = dict(first, version="Z_COPY")
    aliased = decide([first, competitor, alias, row(B)])
    assert aliased["order"] == baseline["order"]
    result = aliased["decisions"][A]
    assert (result["winner"], result["priority"], result["side"]) == ("BREAKOUT", 3, "BUY")
    assert result["members"][-1] == dict({k: v for k, v in alias.items() if k != "identity"},
                                        disposition="ALIAS", canonical=first["version"])


@pytest.mark.parametrize("name", ["A_COPY", "Z_COPY"])
def test_equal_priority_alias_name_cannot_move_winning_definition_or_capital_order(name):
    rows = [row(version="TREND"), row(version="SWING", definition=SECOND), row(B)]
    alias = dict(rows[0], version=name)
    baseline = decide(rows)
    for values in permutations(rows+[alias]):
        result = decide(list(values))
        assert result["order"] == baseline["order"] == [A, B]
        original, current = baseline["decisions"][A], result["decisions"][A]
        assert current["winner_definition"] == original["winner_definition"] == FIRST
        assert current["side"] == original["side"] == "BUY"
        assert current["winner"] == min("TREND", name)


@pytest.mark.parametrize("priority", [0, 99])
def test_untrusted_alias_priority_cannot_reorder_competitors(priority):
    first = row(priority=1)
    rows = [first, row(version="COMPETITOR", definition=SECOND, priority=2), row(B)]
    assert decide(rows)["decisions"][A]["winner_definition"] == FIRST
    for values in permutations(rows+[dict(first, version="COPY", priority=priority)]):
        result = decide(list(values))
        assert result["order"] == [B]
        assert result["decisions"][A]["reason"] == "DUPLICATE_CONFLICT"
        assert result["decisions"][A]["winner_definition"] is None


@pytest.mark.parametrize("status,reason", [
    ("TIMEOUT", "PEER_TIMEOUT"), ("UNAVAILABLE", "PEER_MISSING"), ("REJECTED", "LATE_PEER"),
    ("WARMUP", None), ("MISSING_INPUT", None), ("UNRECOGNIZED_FAILURE", None),
])
def test_one_required_failure_vetoes_its_identity_only(status, reason):
    missing = row(version="SMT", definition=SECOND, priority=10, status=status, side=None, reason=reason)
    result = decide([row(), missing, row(B, side="SELL")])
    assert result["order"] == [B]
    assert result["decisions"][B]["side"] == "SELL"
    blocked = result["decisions"][A]
    assert blocked["winner"] is blocked["priority"] is blocked["side"] is None
    assert blocked["reason"] == (reason or status)
    assert blocked["blockers"] == [reason or status]
    assert blocked["members"][0]["disposition"] == "ABSTAINED"
    assert blocked["members"][1]["status"] == status
    assert blocked["members"][1]["reason"] == reason


def test_no_setup_and_exclusion_are_distinct_and_neutral():
    off = row(version="OFF", priority=0, cutoff_ms=1, status="EXCLUDED", reason="UNSUPPORTED_VENUE", side=None)
    quiet = row(definition=SECOND, status="NO_SIGNAL", side=None)
    result = decide([off, quiet, dict(off, identity=B), dict(off, identity=C), row(C)])
    assert result["order"] == [C]
    assert result["decisions"][A]["reason"] == "NO_SIGNAL"
    assert result["decisions"][B]["reason"] == "EXCLUDED"
    assert result["decisions"][C]["reason"] == "SIGNAL"
    assert result["decisions"][C]["cutoff_ms"] == quiet["cutoff_ms"]
    assert result["decisions"][C]["members"][0]["disposition"] == "EXCLUDED"
    assert decide([]) == {"order_authority": False, "decisions": {}, "order": []}


def test_opposite_signals_have_no_majority_and_no_priority_override():
    rows = [row(priority=0), row(version="BUY_TWO", definition=SECOND),
            row(version="BEAR", definition=THIRD, side="SELL", priority=100)]
    for values in permutations(rows):
        result = decide(list(values))
        assert result["order"] == []
        assert result["decisions"][A]["reason"] == "CONFLICTING_SIGNALS"
        assert result["decisions"][A]["winner"] is None


@pytest.mark.parametrize("change", [
    dict(priority=5), dict(definition=SECOND), dict(reason="OTHER"),
    dict(version="ALIAS", side="SELL"), dict(version="ALIAS", status="NO_SIGNAL", side=None),
])
def test_disagreeing_duplicates_never_use_last_completion(change):
    rows = [row(), row(**change), row(B)]
    result = decide(rows)
    assert result == decide(list(reversed(rows)))
    assert result["order"] == [B]
    assert result["decisions"][A]["reason"] == "DUPLICATE_CONFLICT"
    members = result["decisions"][A]["members"]
    assert len(members) == 2
    assert all(m["canonical"] is None and m["disposition"] == "DUPLICATE_CONFLICT" for m in members)


@pytest.mark.parametrize("status,side,reason", [
    ("SIGNAL", "BUY", "PEER_TIMEOUT"), ("SIGNAL", "SELL", "SPREAD_FILTER"),
    ("NO_SIGNAL", None, "PEER_TIMEOUT"), ("TIMEOUT", None, "SIGNAL"),
    ("REJECTED", None, "NO_SIGNAL"), ("UNAVAILABLE", None, "MOVE_FILTER"),
])
def test_failure_and_success_codes_cannot_be_mixed(status, side, reason):
    result = decide([row(status=status, reason=reason, side=side), row(B)])
    assert result["decisions"][A]["reason"] == "INVALID_OUTCOME"
    assert result["decisions"][A]["side"] is None
    assert result["order"] == [B]


@pytest.mark.parametrize("reason", ["SPREAD_FILTER", "MOVE_FILTER", "PEER_FILTER"])
def test_known_filters_are_valid_neutral_observations(reason):
    filtered = row(version="FILTERED", definition=THIRD, status="NO_SIGNAL", side=None, reason=reason)
    assert decide([filtered])["decisions"][A]["reason"] == "NO_SIGNAL"
    assert decide([filtered, row()])["order"] == [A]


def test_multi_failure_cutoff_and_all_reasons_preserved():
    rows = [row(), row(version="SMT", definition=SECOND, status="TIMEOUT", side=None, reason="PEER_TIMEOUT"),
            row(version="TREND", definition=THIRD, status="WARMUP", side=None, cutoff_ms=1)]
    item = decide(rows)["decisions"][A]
    assert item["cutoff_ms"] is item["side"] is item["winner"] is None
    assert item["blockers"] == ["CUTOFF_MISMATCH", "PEER_TIMEOUT", "WARMUP"]
    assert item["reason"] == "CUTOFF_MISMATCH"


def test_malformed_outcome_cannot_supply_a_direction():
    result = decide([row(side=None), row(B, status="NO_SIGNAL"), row(C)])
    assert result["order"] == [C]
    assert all(result["decisions"][k]["reason"] == "INVALID_OUTCOME" for k in (A, B))


@pytest.mark.parametrize("bad", [
    row(identity="bad"), row(definition=""), row(version=""), row(priority=True), row(priority=-1),
    row(cutoff_ms=2**53), row(cutoff_ms=1.5), row(reason="raw exception"), row(extra="unsupported"),
    row(status=None), row(side="LONG"), {}, None,
])
def test_malformed_envelopes_do_not_produce_partial_rankings(bad):
    with pytest.raises(ValueError, match="^Invalid strategy completion$"):
        decide([row(B), bad])
