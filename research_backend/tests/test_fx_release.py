"""FX release checks using synthetic quotes only."""

import numpy as np
import pytest

from scripts import execution_learning as ml
from scripts import fx_entry_pipeline as pipeline
from scripts import fx_gross_study as gross
from scripts import fx_retest_learning as fx
from scripts import fx_score_audit as audit


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("move", [320, -120])
def test_same_batch_trigger_waits_for_new_timestamp(side, move):
    t = np.array([0, 120, 370, 370, 370, 500, 660000], dtype=np.int64)
    b = 600 + side * np.array([0, -5, -5, move, -5, -20, 10], dtype=np.int64)
    bounds = (590, 596) if side == 1 else (604, 610)
    fills = []
    result = fx.retest(
        t, b, b + 2, 0, side, *bounds, 600, 250, 660000, strict_cost=True, on_fill=lambda n, z: fills.append((n, z))
    )
    assert fills == [(2, 5)]
    assert result == (500, -27)


@pytest.mark.parametrize("delay", [250, 500, 1000])
def test_replay_and_forecast_share_timing_policy_and_attribution(delay):
    day = "2025-03-11"
    start = int(np.datetime64(day, "ms").astype(np.int64))
    at = start + 180 * 60000
    t = start + np.arange(1440, dtype=np.int64) * 60000
    b = np.where(t < at - 60000, 600, 610).astype(np.int64)
    t = np.insert(t, 181, at + np.array([120, 120 + delay, 120 + delay, 1200]))
    b = np.insert(b, 181, [605, 605, 925, 590])
    # Completed range before formation must satisfy the volatility-cost screen.
    t = np.insert(t, 179, at - 90000)
    b = np.insert(b, 179, 900)
    tape = t, b, b + 2
    rows, costs = pipeline.observe("EURUSD", day, tape, delay)
    first = rows[0]
    assert first.minute == 180 and first.net == -27
    assert first.quote_policy == ml.FX_STRICT
    assert fx.events("EURUSD", day, *tape)[0].quote_policy == ml.FX_LEGACY
    c = costs[180]
    assert c["delay_ms"] == delay
    assert c["opened"] == at + 120 + delay and c["closed"] == at + 1200
    assert c["gross"] - c["spread"] - c["slip"] - c["fees"] == first.net
    arms, _ = gross.replay("EURUSD", day, tape, delay)
    (trade,) = arms["screen"]["trades"]
    assert trade["delay_ms"] == delay and trade["net"] == first.net
    assert trade["opened"] == c["opened"] and trade["exit"] == c["closed"]


def test_quality_uses_both_cost_limits_and_remaining_window():
    assert fx.eligible("EURUSD", 1230, 5, 50.0)
    assert not fx.eligible("EURUSD", 1231, 5, 50.0)
    assert not fx.eligible("EURUSD", 180, 6, 50.0)
    assert not fx.eligible("EURUSD", 180, 5, 1.0)
    for spread in (-1, 1.5, True):
        assert not fx.eligible("EURUSD", 180, spread, 50.0)
    assert not fx.eligible("EURUSD", 180, 1, np.inf)


def test_archived_model_must_predate_decision(monkeypatch):
    from scripts import ai_comparison_models as am
    from scripts import boosting

    model = dict(
        meta=dict(
            holdout=dict(eligible=True, sufficient=True, cutoff=0.1),
            model_format=boosting.FORMAT,
            model_sha256="test",
            entry=dict(kind="ranking"),
        )
    )
    at = int(np.datetime64("2026-01-02T00:00", "ms").astype(np.int64))
    facts = dict(
        symbol="EURUSD",
        side="BUY",
        bid=120100,
        ask=120103,
        spread=3,
        close_ms=at,
        quote_ms=at + 2,
        stop_points=100,
        target_points=300,
    )
    history = {s: (np.arange(10), {}) for s in am.forward.GROUPS["Forex"]}
    vote = dict(score=0.2, cutoff=0.1, reason="ABOVE_CUTOFF", verdict="PASS")
    monkeypatch.setattr(am, "score", lambda *_: vote)
    for end in (None, "2026-01-02", "2026-01-03"):
        result = audit.evaluate(model, history, facts, run_end=end)
        assert result["category"] == "INELIGIBLE_MODEL" and result["raw"] == vote
    assert audit.evaluate(model, history, facts, run_end="2026-01-01")["category"] == "RESEARCH_PASS"
    with pytest.raises(ValueError):
        audit.evaluate(model, history, facts, run_end="20260101")
    for invalid in (dict(side="HOLD"), dict(close_ms=at + 1)):
        with pytest.raises(ValueError, match="contract"):
            audit.evaluate(model, history, dict(facts, **invalid))
