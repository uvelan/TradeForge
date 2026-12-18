"""Cutoff, annotation and arithmetic checks on local teaching data only."""

from itertools import product
import json
import re

import pytest

from research_backend.app.practice_cases import cases, frame
from scripts.journal_examples import EXAMPLES


METHODS = dict(fx="indicator.fair_value_gap", india="cash.signal.vwap",
               investment="invest.split", agent="agent.abstain")


def facts(row):
    return {x["label"]: x["value"] for x in row["facts"]}


def test_public_index_stable_and_detached_from_rendered_frames():
    items = cases()
    assert {i["id"]: i["method"] for i in items} == METHODS
    for i in items:
        assert i["variants"] == ["A", "B", "C"]
        assert set(i) == {"id", "title", "method", "variants"}
    items[0]["variants"].clear()
    assert cases()[0]["variants"] == ["A", "B", "C"]
    row = frame("fx", "A", 3, True)
    row["bars"][0]["open"] = 0
    row["choices"].clear()
    assert frame("fx", "A", 3, True)["bars"][0]["open"] == 1.0994
    assert frame("fx", "A", 3, True)["choices"]
    revisions = {frame(key, variant, 0)["revision"] for key, variant in product(METHODS, "ABC")}
    assert len(revisions) == 12


@pytest.mark.parametrize("key,variant", list(product(METHODS, "ABC")))
def test_blind_mode_and_rewind_withhold_later_bars_peer_and_answers(key, variant):
    initial = frame(key, variant, 0)
    stop = initial["decision_step"]
    final = frame(key, variant, initial["count"]-1, True)
    assert 0 < stop < final["step"]
    assert frame(key, variant, 99) == frame(key, variant, stop)
    previous = -1
    for i in range(initial["count"]):
        row = frame(key, variant, i, True)
        blind = frame(key, variant, i)
        assert row["mode"] == "SYNTHETIC" and row["order_authority"] is False
        assert row["method"] == METHODS[key] and row["variant"] == variant
        assert row["step"] == i and row["at_ms"] > previous
        previous = row["at_ms"]
        assert row["revision"] == initial["revision"] and re.fullmatch("[0-9a-f]{64}", row["revision"])
        assert all(type(f["value"]) is str for f in row["facts"])
        assert json.loads(json.dumps(row, allow_nan=False)) == row
        assert "answer" not in blind and "explanation" not in blind and "steps" not in blind
        if i < stop:
            assert row == blind
        else:
            assert row["answer"] in row["choices"] and row["explanation"]
        for field in ("bars", "peer"):
            assert row[field] == [b for b in final[field] if b["at_ms"] <= row["at_ms"]]
            stamps = [b["at_ms"] for b in row[field]]
            assert stamps == sorted(set(stamps))
            for b in row[field]:
                assert 0 < b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"]
        if row["peer_symbol"]:
            assert [b["at_ms"] for b in row["peer"]] == [b["at_ms"] for b in row["bars"]]
        assert frame(key, variant, i) == blind


@pytest.mark.parametrize("variant,answer", [("A", 1), ("B", 2), ("C", 0)])
def test_gap_requires_third_close_then_retest_and_exact_reward(variant, answer):
    from research_backend.app.fvg import gap_bounds

    provisional = frame("fx", variant, 1)
    assert len(provisional["bars"]) == len(provisional["peer"]) == 2
    assert "zone" not in provisional
    confirmed = frame("fx", variant, 2)
    first, _, third = confirmed["bars"]
    gap = gap_bounds(first["high"], first["low"], third["high"], third["low"])
    if gap:
        assert confirmed["zone"] == {"low": gap[1], "high": gap[2]} == {"low": 1.1, "high": 1.1006}
    else:
        assert "zone" not in confirmed and variant == "C"
    assert all(l["label"] != "Ask" for l in confirmed["levels"])
    cut = frame("fx", variant, 3, True)
    assert cut["at_ms"] > third["at_ms"] and cut["peer_symbol"] == "GBPUSD"
    levels = {l["label"]: round(l["price"]*100000) for l in cut["levels"]}
    cost = EXAMPLES["A"]["extra_cost_points"]
    risk = levels["Ask"] - levels["Stop bid"] + cost
    reward = levels["Target bid"] - levels["Ask"] - cost
    assert (risk, reward) == (110, 230 if variant == "B" else 210)
    assert cut["answer"] == cut["choices"][answer]
    assert (answer == 2) == bool(gap and reward >= 2*risk)


@pytest.mark.parametrize("variant,answer", [("A", 0), ("B", 1), ("C", 2)])
def test_reference_crossing_and_reentry_match_cash_rule(variant, answer):
    from research_backend.app.markets import portfolio
    from research_backend.app.markets.eligibility import MAX_AGE_MS

    rules = portfolio.Rules(signal="VWAP", side="BUY", window=5, volume_pct=100, capital=100000,
                            risk=50, daily_loss=150, stop=50, reward=2, slots=3, slip=5)
    simple = frame("india", variant, 2)["bars"]
    assert sum(round((b["high"]+b["low"]+b["close"])*100)*b["volume"] for b in simple) == 4050000*3
    assert len(frame("india", variant, 4)["bars"]) == 8
    cut = frame("india", variant, 6, True)
    assert cut["answer"] == cut["choices"][answer]
    final = frame("india", variant, 10, True)
    rows = [[b["at_ms"]-60000, *[round(b[k]*100) for k in ("open", "high", "low", "close")],
             b["volume"]] for b in final["bars"]]
    assert portfolio.signal(rules, rows[3:9]) == int(variant != "C")
    assert portfolio.signal(rules, rows) == 1 and facts(final)["Next reclaim"] == "Yes"
    age = int(facts(cut)["Quote age"].split()[0])*1000
    assert (age > MAX_AGE_MS) == (variant == "B")
    assert facts(frame("india", variant, 8, True))["Wins"] == "0"
    assert facts(final)["Wins"] == ("1" if variant == "A" else "0")
    assert "WIN_TARGET_REACHED" not in json.dumps(frame("india", variant, 99))


def test_only_flat_episode_triggers_lock_and_survives_same_day_restore():
    from research_backend.app import paper_goals

    policy, counters = paper_goals.Policy(), {}
    item = dict(identity="a"*64, venue="NSE", isin="INE000A01001")
    start, partial, closed, restored = (frame("india", "A", i, True) for i in (6, 8, 9, 10))
    paper_goals.reserve(counters, policy, item, start["at_ms"], "synthetic")
    assert paper_goals.summary(counters, policy, item, partial["at_ms"])["wins"] == 0
    assert facts(partial)["Shares held"] == "5"
    assert facts(closed)["Net"] == "₹15.50" and facts(closed)["Shares held"] == "0"
    paper_goals.close(counters, policy, item, closed["at_ms"], "synthetic", 1550, "TARGET")
    reason = paper_goals.reason(json.loads(json.dumps(counters)), policy, item, restored["at_ms"])
    assert reason == facts(restored)["Entry lock"] == "WIN_TARGET_REACHED"


@pytest.mark.parametrize("variant,answer", [("A", 0), ("B", 2), ("C", 1)])
def test_split_uses_dated_basis_and_no_hindsight(variant, answer):
    first = frame("investment", variant, 0, True)
    assert "adjusted_bars" not in first and facts(first)["Annual EPS"] == "Unavailable"
    assert "adjusted_bars" not in frame("investment", variant, 1, True)
    cut = frame("investment", variant, 2, True)
    assert cut["answer"] == cut["choices"][answer]
    assert [b["close"] for b in cut["adjusted_bars"][:2]] == [200, 200]
    assert [b["close"] for b in cut["bars"][:2]] == [400, 400]
    assert cut["adjusted_bars"][2] == cut["bars"][2]
    assert facts(cut)["Holding value"] == ("₹4,400" if variant == "C" else "₹4,000")
    replay = frame("investment", variant, 3, True)
    assert facts(replay)["Action ID"] == facts(cut)["Action ID"] and facts(replay)["Shares"] == "20"
    amendment = frame("investment", variant, 4, True)
    assert facts(amendment)["Filing"] == "F2" and facts(amendment)["Comparable EPS"] == "₹11"
    assert "F2" not in json.dumps(frame("investment", variant, 99))
    if variant == "B":
        assert facts(cut)["EPS on original basis"] == "Unavailable"


def test_counterfactuals_do_not_classify_a_rally_without_an_entry():
    for i in range(4):
        a, b = (frame("agent", v, i, True) for v in "AB")
        for key in ("variant", "revision"):
            del a[key], b[key]
        assert a == b
    for v, outcome in zip("ABC", ["Missed winner", "Avoided loss", "Unknown"]):
        decision = frame("agent", v, 2, True)
        assert decision["answer"] == ("Proposal A" if v == "C" else "Wait")
        assert "Shadow outcome" not in facts(decision)
        assert "Shadow entry" not in facts(frame("agent", v, 99))
        after = frame("agent", v, 4, True)
        assert facts(after)["Shadow outcome"] == outcome and facts(after)["Actual orders"] == "0"
        assert frame("agent", v, 99)["bars"] == after["bars"][:-1]


@pytest.mark.parametrize("args", [
    ("unknown", "A", 0), ("fx", "other", 0), ("india", "B", -1),
    ("agent", "A", True), ("fx", "A", 9, "false"), ("agent", "A", 2, 1),
])
def test_invalid_parameters_are_never_coerced(args):
    with pytest.raises(ValueError):
        frame(*args)
