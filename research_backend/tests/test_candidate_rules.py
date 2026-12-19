"""Offline, deterministic comparisons with the same pinned rules as the paper dispatcher."""

from collections import Counter
from copy import deepcopy
import json
import re
from types import SimpleNamespace

import pytest

from research_backend.app import candidate_rules as rules, paper_baselines, strategy_dispatch as dispatch
from research_backend.app.markets.contracts import canonical, digest
from test_paper_baselines import GAP, TREND, item, snapshot


def cut(symbol="EURUSD", venue="FX", prices=None, spread=10, shift=0):
    instrument = item(symbol, venue)
    data = snapshot(instrument, prices or (GAP if venue == "FX" else TREND))
    data["features"]["spread"] = spread
    data["at_ms"] += shift
    for field in ("expected_close_ms", "last_close_ms"):
        data["primary"][field] += shift
    for bar in data["bars"]:
        bar["start_ms"] += shift
        bar["end_ms"] += shift
    quote = dict(bid=112000, ask=112000+spread, observed_ms=data["at_ms"]-2000)
    return dispatch.freeze(dict(assessment=data, pin=digest(data), registry_id=digest(instrument),
                                item=dict(instrument, mapping_version="a"*64, provider="SYNTHETIC"),
                                quote=SimpleNamespace(model_dump=lambda: quote)))


def compared(result):
    return [t for t in result["trials"] if t["role"] in {"BASELINE", "SINGLE", "COMBINATION"}]


class Serial:
    """Run the dispatcher's own dependency callbacks synchronously with no executor or service."""

    def evaluate(self, tasks, timeout_ms):
        results = {}
        for task in tasks:
            values = {k: results[k]["value"] for k in task.dependencies}
            results[task.key] = dict(status="OK", value=task.run(values))
        return results


@pytest.mark.parametrize("venue,prices,side", [
    ("FX", GAP, "BUY"), ("FX", GAP[::-1], "SELL"),
    ("NSE", TREND, "BUY"), ("BSE", TREND[::-1], None),
])
def test_every_possible_filter_combination_matches_real_dispatch(venue, prices, side):
    a = cut("EURUSD" if venue == "FX" else "ONE", venue, prices)
    b = cut("GBPUSD" if venue == "FX" else "TWO", venue)
    report = rules.generate(a, b)
    main, peer = a["item"]["identity"], b["item"]["identity"]
    trials = compared(report)
    baseline = trials[0]
    assert baseline["version"] == paper_baselines.definition(a["item"])["id"]
    assert baseline["side"] == side
    configs = [dispatch.Rule(t["version"], **t["terms"]) for t in trials]
    outcome = dispatch.evaluate(Serial(), {main: a, peer: b}, {main: configs, peer: []})
    members = {m["version"]: m for m in outcome["decisions"][main]["members"]}
    assert len(members) == len(trials) == 8
    for trial in trials:
        row = members[trial["version"]]
        assert row["definition"] == trial["definition"]
        assert row["status"] == trial["status"] and row["side"] == trial["side"]
        assert (row["reason"] or row["status"]) == trial["reason"]


def test_design_is_bounded_replayable_and_every_component_has_an_ablation(monkeypatch):
    a, b = cut(), cut("GBPUSD")
    original = deepcopy((a, b))
    calls = []
    native = paper_baselines.signal
    def count(instrument, assessment):
        calls.append(instrument["identity"])
        return native(instrument, assessment)
    monkeypatch.setattr(paper_baselines, "signal", count)
    report = rules.generate(a, b)
    assert calls == [a["item"]["identity"], b["item"]["identity"]]
    assert (a, b) == original
    assert report["order_authority"] is False
    assert canonical(report) == canonical(rules.generate(a, b))
    assert json.loads(canonical(report), parse_float=lambda _: pytest.fail("Floating output")) == report
    trials = report["trials"]
    assert len(trials) == 13 <= rules.MAX_TRIALS == 32
    assert Counter(t["role"] for t in trials) == dict(BASELINE=1, NO_ACTION=1, SINGLE=3, COMBINATION=4, REJECTED=4)
    index = {t["id"]: t for t in trials}
    assert len(index) == len(trials)
    assert all(re.fullmatch("[a-f0-9]{64}", k) for k in index)
    assert all(re.fullmatch("[A-Z][A-Z0-9_]{0,63}", t["version"]) for t in trials)
    assert len({t["definition"] for t in compared(report)}) == 8
    for trial in compared(report):
        grammar = trial["grammar"]
        assert all(grammar[k].startswith("PAPER_SESSION_") for k in ("entry", "invalidation", "exit", "management"))
        components = set(grammar["confirmation"])
        assert len(components) == len(trial["without"])
        for component, key in zip(grammar["confirmation"], trial["without"]):
            assert set(index[key]["grammar"]["confirmation"]) == components-{component}
    rejected = {t["reason"]: t for t in trials if t["role"] == "REJECTED"}
    assert set(rejected) == {"UNSUPPORTED_FRAME", "UNSUPPORTED_COMPONENT",
                             "CONTRADICTORY_DIRECTIONS", "DUPLICATE_DEFINITION"}
    assert rejected["DUPLICATE_DEFINITION"]["duplicate_of"] == trials[0]["id"]
    assert all(t["status"] == "REJECTED" and t["side"] is None for t in rejected.values())
    skip, = [t for t in trials if t["role"] == "NO_ACTION"]
    assert skip["reason"] == "ABSTAIN" and skip["side"] is None


def test_stable_identity_over_time_and_market_changes():
    first = rules.generate(cut(), cut("GBPUSD"))
    day = 86_400_000
    second = rules.generate(cut(prices=GAP[::-1], spread=22, shift=day), cut("GBPUSD", shift=day))
    assert first["context"]["trend"] == "UP" and second["context"]["trend"] == "DOWN"
    assert first["context"]["volatility"] == "HIGHER" and first["context"]["range_ticks"] == 40
    assert first["context"]["activity"] == "UNCHANGED" and first["context"]["quote_count"] == 4
    assert first["context"]["events"] == "UNKNOWN" and second["context"]["spread"] == "WIDE"
    for a, b in zip(first["trials"], second["trials"], strict=True):
        assert (a["id"], a["definition"], a["without"]) == (b["id"], b["definition"], b["without"])
    assert any(t["reason"] == "SPREAD_FILTER" for t in second["trials"])
    assert any(t["reason"] == "PEER_FILTER" for t in second["trials"])


def test_cash_thresholds_are_scaled_by_ticks_and_equality_is_inclusive():
    prices = [10000]+[10005]*5+[10015]
    good = rules.generate(cut("ONE", "NSE", prices), cut("TWO", "BSE"))
    assert all(t["status"] == "SIGNAL" for t in compared(good))
    weak = rules.generate(cut("ONE", "NSE", [10000]+[10005]*5+[10010], spread=15))
    assert {t["reason"] for t in compared(weak)} == {"SIGNAL", "MOVE_FILTER", "SPREAD_FILTER", "PEER_MISSING"}


@pytest.mark.parametrize("condition,reason", [
    ("missing", "PEER_MISSING"), ("future", "PEER_MISALIGNED"), ("old", "PEER_MISALIGNED"),
    ("same", "PEER_INCOMPATIBLE"), ("cash", "PEER_INCOMPATIBLE"), ("gap", "PEER_UNAVAILABLE"),
    ("bad_pin", "PEER_UNAVAILABLE"),
])
def test_unknown_peers_never_contribute_evidence(condition, reason, monkeypatch):
    a, peer = cut(), cut("GBPUSD")
    if condition == "missing":
        peer = None
    elif condition == "future":
        peer["assessment"]["at_ms"] += 1
    elif condition == "old":
        peer = cut("GBPUSD", shift=-60000)
    elif condition == "same":
        peer = a
    elif condition == "cash":
        peer = cut("ONE", "NSE")
    elif condition == "gap":
        peer["assessment"]["bars"][-1]["gap"] = True
    else:
        peer["pin"] = "bad"
    native = dispatch._features
    def check(payload):
        assert json.loads(payload) == a
        return native(payload)
    monkeypatch.setattr(dispatch, "_features", check)
    result = rules.generate(a, peer)
    assert result["context"]["peer"] == reason
    for trial in compared(result):
        if "PEER" in trial["grammar"]["confirmation"]:
            assert trial["status"] == "UNAVAILABLE" and trial["side"] is None and trial["reason"] == reason
        else:
            assert trial["side"] == "BUY"


@pytest.mark.parametrize("condition", [
    "unclosed", "future", "wrong_window", "wrong_frame", "change", "sma", "unknown_feature", "stale",
    "not_ready", "forged_authority", "off_tick", "negative_spread", "float", "wrong_identity",
])
def test_unready_or_altered_cut_cannot_issue_any_signal(condition, monkeypatch):
    root = cut("ONE", "NSE")
    data = root["assessment"]
    if condition == "unclosed":
        data["bars"][-1]["closed"] = False
    elif condition == "future":
        data["bars"][-1]["end_ms"] += 60000
    elif condition == "wrong_window":
        data["lookback"] += 1
    elif condition == "wrong_frame":
        data["frame"] = "M5"
    elif condition == "change":
        data["features"]["bid_change"] *= -1
    elif condition == "sma":
        data["features"]["ask_sma"] += 1
    elif condition == "unknown_feature":
        data["features"]["score"] = 1
    elif condition == "stale":
        data["primary"]["age_ms"] = 10001
    elif condition == "not_ready":
        data["ready"] = False
    elif condition == "forged_authority":
        data["order_authority"] = True
    elif condition == "off_tick":
        data["features"]["spread"] = 11
    elif condition == "negative_spread":
        data["features"]["spread"] = -5
    elif condition == "float":
        data["features"]["spread"] = 10.0
    else:
        root["item"]["identity"] = "a"*64
    monkeypatch.setattr(dispatch, "_features", lambda _: pytest.fail("Invalid input reached evaluator"))
    report = rules.generate(root)
    assert report["context"]["trend"] == report["context"]["spread"] == "UNKNOWN"
    assert all(t["status"] == "UNAVAILABLE" and t["side"] is None for t in compared(report))


def test_no_user_grammar_or_unbound_definition_is_accepted():
    for entry in [dict(cut(), setup="RSI"), dict(cut(), pin="bad"), dict(cut(), item=item("USDJPY"))]:
        with pytest.raises(ValueError):
            rules.generate(entry)
