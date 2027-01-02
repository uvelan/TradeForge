"""Offline execution alignment. No service or broker fixture."""

from datetime import date

import numpy as np
import pytest

from scripts import fx_score_audit as fx
from scripts import india_execution_study as india
from scripts.india_cost_study import Book, cost, friction


def bars():
    b = np.full((360, 6), 30000, dtype=np.int64)
    b[:, 0] = np.arange(360)
    b[:, 5] = 100
    b[31, 4] = 30100
    b[45, 4] = 30500
    b[46, 1] = 29900
    return b


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
@pytest.mark.parametrize("slip", [0, 2, 5])
def test_label_matches_actual_book_even_with_late_exit(venue, slip):
    b = bars()
    for missing in [False, True]:
        if missing:
            b[46, 5] = 0
        book = Book(venue, "timer", slip)
        book.session(date(2022, 1, 4), [(30, "ITC", b, True)])
        (t,) = book.trades
        label = india.timer_label(venue, b, 30, slip)
        assert label == pytest.approx(10000 * t["net"] / t["buy"])
        assert label < 0
        assert t["buy"] == 30100 + friction(30100, slip)
        assert t["fees"] == cost(venue, t["buy"], t["sell"])


def test_gaps_and_invalid_inputs():
    b = bars()
    b[31, 5] = 0
    assert np.isnan(india.timer_label("NSE", b, 30))
    b = bars()
    b[46:, 5] = 0
    assert np.isnan(india.timer_label("BSE", b, 30))
    for m in (-1, 31, 345):
        with pytest.raises(ValueError):
            india.timer_label("NSE", b, m)
    with pytest.raises(ValueError):
        india.timer_label("NSE", b, 30, -2)


def test_validation_requires_positive_after_costs_and_coverage():
    for count, net, pending in [(100, 0, None), (200, -1, None), (1, 5, None), (100, 5, {})]:
        assert not india.qualified(dict(closed=count, net=net, unresolved=pending))
    assert india.qualified(dict(closed=100, net=5, unresolved=None))
    assert india.positive(np.array([-1.0, 0.0, 0.1]), -3.0).tolist() == [False, False, True]
    assert india.positive(np.array([1.0, 2.0]), 2.0).tolist() == [False, True]


def vote(**kw):
    return dict(dict(score=0.2, cutoff=0.01, reason="ABOVE_CUTOFF", verdict="PASS"), **kw)


def test_cost_and_eligibility_can_only_veto():
    assert fx.check(vote(), 5, True) == "RESEARCH_PASS"
    assert fx.check(vote(), 6, True) == "PAPER_COST"
    assert fx.check(vote(), 0, False) == "INELIGIBLE_MODEL"
    assert fx.check(vote(score=0.0, cutoff=0.0), 1, True) == "NO_NET_MARGIN"
    assert fx.check(vote(score=-0.01), 1, True) == "INVALID_SCORE"
    for reason in ("BELOW_CUTOFF", "COST_LIMIT", "RISK_FILTER"):
        assert fx.check(dict(verdict="SKIP", reason=reason), 0, True) == reason
    for bad in (True, -1, np.nan, None):
        with pytest.raises(ValueError):
            fx.check(vote(), bad, True)
    for bad in (np.inf, np.nan, None, False):
        assert fx.check(vote(score=bad), 1, True) == "INVALID_SCORE"
    assert fx.check(vote(), 1, "true") == "INELIGIBLE_MODEL"


def test_replay_orders_keys_and_preserves_cumulative_cap():
    from scripts.india_cost_study import LISTINGS

    data = np.tile(bars(), (2, len(LISTINGS), 1, 1))
    data[0, 0, 31, 4] = 99900
    selected = np.ones(3, dtype=bool)
    days = np.array([1, 0, 0])
    symbols = np.array([0, 1, 0])
    minutes = np.array([30, 30, 30])
    result = india.replay("NSE", data, days, symbols, minutes, selected)
    assert result["blocked"] == {"CAP": 1}
    assert [r["day"] for r in result["trades"]] == ["0", "1"]
    assert result["trades"][1]["commitment"] > result["trades"][0]["commitment"]
    symbols[1] = 0
    with pytest.raises(ValueError, match="duplicate"):
        india.replay("NSE", data, days, symbols, minutes, selected)
    selected[2] = False
    data[0, 0, 21, 5] = 0
    with pytest.raises(ValueError, match="trigger"):
        india.replay("BSE", data, days, symbols, minutes, selected)


def test_decision_uses_own_model_and_predecision_history(monkeypatch):
    from scripts import ai_comparison_models as am
    from scripts import boosting

    facts = dict(
        symbol="EURUSD",
        side="BUY",
        bid=120100,
        ask=120103,
        spread=3,
        quote_ms=600002,
        close_ms=600000,
        stop_points=100,
        target_points=300,
    )
    holdout = dict(cutoff=0.01, sufficient=True, eligible=False)
    model = dict(
        meta=dict(holdout=holdout, model_format=boosting.FORMAT, model_sha256="test", entry=dict(kind="ranking"))
    )
    history = {s: (np.arange(10), {}) for s in am.forward.GROUPS["Forex"]}
    monkeypatch.setattr(am, "score", lambda *_: vote())
    result = fx.evaluate(model, history, facts)
    assert result["raw"]["verdict"] == "PASS"
    assert result["category"] == "INELIGIBLE_MODEL"
    assert result["order_authority"] is False
    assert result["paper_cost_points"] == 13
    with pytest.raises(ValueError, match="contract"):
        fx.evaluate(model, history, dict(facts, stop_points=101))
    with pytest.raises(ValueError, match="history"):
        fx.evaluate(model, dict(history, EURUSD=(np.array([10, 9]), {})), facts)
    with pytest.raises(ValueError, match="history"):
        fx.evaluate(model, dict(history, EURUSD=(np.arange(11), {})), facts)
    holdout["cutoff"] = 0.02
    with pytest.raises(ValueError, match="threshold"):
        fx.evaluate(model, history, facts)


def test_gated_walk_never_uses_a_future_validation_result(monkeypatch):
    from scripts import india_validation, india_walk
    from scripts.india_cost_study import LISTINGS

    days = np.array(["2022-01-01", "2022-02-01", "2023-01-01", "2024-01-01"])
    data = (np.ones((4, 1)), np.zeros(4), days, np.repeat(next(iter(LISTINGS)), 4), np.full(4, 30))
    tape = np.tile(bars(), (4, len(LISTINGS), 1, 1))

    class Model:
        def predict(self, x, **kwargs):
            return np.ones(len(x))

    def splits(d):
        for i in (2, 3):
            yield str(d[i]), d < d[i - 1], d == d[i - 1], d == d[i]

    def train(x, y, fit, valid, config):
        assert config[1] == "regression"
        assert np.all(y[fit] < 0)
        assert max(days[fit]) < min(days[valid])
        return Model()

    monkeypatch.setattr(india_validation, "folds", splits)
    monkeypatch.setattr(india_walk, "train", train)
    reports = iter([dict(closed=100, unresolved=None, net=-1), dict(closed=100, unresolved=None, net=1)])
    monkeypatch.setattr(india, "replay", lambda *_: next(reports))
    journal, positive, validated = india.walk_forward("NSE", data, tape, days)
    assert positive.tolist() == [False, False, True, True]
    assert validated.tolist() == [False, False, False, True]
    assert all(fold["valid_end"] < fold["first"] for fold in journal)
