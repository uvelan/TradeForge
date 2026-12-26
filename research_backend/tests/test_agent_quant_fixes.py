"""Regression tests for TradeForge audit remediation v4 (W1-A: A1, A3, A4)."""
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
import pytest

from research_backend.app import agent_charges, agent_entries, agent_replay
from scripts import ai_comparison_models as models


def _prefix_and_facts(minute, *, bar_range=10):
    t = np.arange(minute - 241, minute, dtype=np.int64)
    base = 110000
    d = {
        "ticks": np.ones(241, dtype=np.int64),
        "bid_open": np.full(241, base, dtype=np.int64),
        "bid_high": np.full(241, base + bar_range, dtype=np.int64),
        "bid_low": np.full(241, base, dtype=np.int64),
        "bid_close": np.full(241, base, dtype=np.int64),
        "ask_open": np.full(241, base + 2, dtype=np.int64),
        "ask_high": np.full(241, base + bar_range + 2, dtype=np.int64),
        "ask_low": np.full(241, base + 2, dtype=np.int64),
        "ask_close": np.full(241, base + 2, dtype=np.int64),
    }
    bars = [dict(open=base, high=base + bar_range, low=base, close=base) for _ in range(3)]
    facts = dict(symbol="EURUSD", side="BUY", close_ms=minute * 60_000,
                 bid=base, ask=base + 2, spread=2, bars=bars)
    prefix = {"EURUSD": (t, d), "GBPUSD": (t.copy(), {k: v.copy() for k, v in d.items()})}
    return prefix, facts


@pytest.mark.parametrize("bad_risk,reason", [
    (0.0, "NO_PATTERN"),
    (-5.0, "NO_PATTERN"),
    (0.4, "NO_PATTERN"),
    (float("nan"), "NO_PATTERN"),
    (float("inf"), "NO_PATTERN"),
    (2.0, "NO_VOLATILITY"),
])
def test_score_guards_nonpositive_nonfinite_risk_and_clamps_remaining(monkeypatch, bad_risk, reason):
    from scripts.ai_execution import CUTOFF
    minute = 1440 * 100 + CUTOFF + 15
    prefix, facts = _prefix_and_facts(minute)
    seen_minutes = []

    def empty_opps(*args, trace=None, **kwargs):
        if trace is not None:
            trace["filter"] = reason
        return pd.DataFrame()

    def fake_horizon(symbol, atr, width, minutes):
        seen_minutes.append(minutes)
        return bad_risk

    monkeypatch.setattr(models.forward.op, "opportunities", empty_opps)
    monkeypatch.setattr(models.forward.op, "horizon_distance", fake_horizon)
    model = {"meta": {"holdout": {"cutoff": 0.1}}}
    out = models.score(model, prefix, facts)
    assert seen_minutes == [0]
    assert out["verdict"] == "SKIP" and out["reason"] == reason
    assert "unavailable model risk" in out["detail"]


def test_score_keeps_cost_ratio_when_risk_is_valid(monkeypatch):
    minute = 1440 * 100 + 600
    prefix, facts = _prefix_and_facts(minute)

    def empty_opps(*args, trace=None, **kwargs):
        trace["filter"] = "NO_PATTERN"
        return pd.DataFrame()

    monkeypatch.setattr(models.forward.op, "opportunities", empty_opps)
    monkeypatch.setattr(models.forward.op, "horizon_distance", lambda *args: 10.0)
    model = {"meta": {"holdout": {"cutoff": 0.1}}}
    out = models.score(model, prefix, facts)
    assert out["verdict"] == "SKIP" and out["reason"] == "NO_PATTERN"
    assert "/ 10 model risk points =" in out["detail"]


@pytest.mark.parametrize("bad_spread", [float("nan"), float("inf")])
def test_score_distinguishes_nonfinite_cost_from_unavailable_risk(monkeypatch, bad_spread):
    minute = 1440 * 100 + 600
    prefix, facts = _prefix_and_facts(minute)
    facts["spread"] = bad_spread

    def empty_opps(*args, trace=None, **kwargs):
        trace["filter"] = "NO_PATTERN"
        return pd.DataFrame()

    monkeypatch.setattr(models.forward.op, "opportunities", empty_opps)
    monkeypatch.setattr(models.forward.op, "horizon_distance", lambda *args: 10.0)
    model = {"meta": {"holdout": {"cutoff": 0.1}}}
    out = models.score(model, prefix, facts)
    assert out["verdict"] == "SKIP" and out["reason"] == "NO_PATTERN"
    assert "Unavailable cost / 10 model risk points" in out["detail"]
    assert "unavailable model risk" not in out["detail"]

    monkeypatch.setattr(models.forward.op, "horizon_distance", lambda *args: float("nan"))
    both = models.score(model, prefix, facts)
    assert "Unavailable cost / unavailable model risk" in both["detail"]


def test_agent_replay_preserves_zero_capital(monkeypatch):
    bars = [
        (i * agent_replay.MINUTE, 100_000, 100_010, 99_990, 100_000, 10)
        for i in range(40)
    ]
    session = dict(id="fx0", venue="FX", symbol="EURUSD", provider="MT5",
                   basis="BID", scale=100_000, missing=0, bars=bars)
    monkeypatch.setattr(agent_replay.paper_baselines, "definition",
                        lambda s: dict(id="FX_GAP_V1", lookback=3))
    monkeypatch.setattr(agent_replay, "_direction", lambda cfg, win: "BUY")
    monkeypatch.setattr(agent_replay.agent_charges, "spreads", lambda s: {})

    # Capture capital passed to _pause directly so zero is provably not replaced by 1_000_000.
    seen_capitals = []
    real_pause = agent_replay._pause

    def spy_pause(result, quantity, scale, capital, override):
        seen_capitals.append(capital)
        return real_pause(result, quantity, scale, capital, override)

    monkeypatch.setattr(agent_replay, "_pause", spy_pause)
    agent_replay.evaluate(session, quantity=1000, capital=0)
    assert seen_capitals == [0, 0]
    agent_replay.evaluate(session, quantity=1000, capital=None)
    assert seen_capitals[2:] == [1_000_000, 1_000_000]


@pytest.mark.parametrize("delta,executed", [(0, True), (-1, False)])
def test_agent_replay_pause_exact_funding_and_one_unit_short(delta, executed):
    # opening=100_000, quantity=1000, scale=100_000 => notional 100_000 cents; reserve=18 => required 100_018.
    event = dict(at=60_000, side="BUY", opening=100_000, closing=100_050, bps=5.0,
                 charges=dict(commission=8, spread=10), reserve=18, spread_source="1 pip estimate")
    result = dict(signals=[event], rejected=dict(history=0, direction=0, breakout=0))
    agent_replay._pause(result, quantity=1000, scale=100_000, capital=100_018 + delta, override=None)
    if executed:
        assert "opening" in event and "skip" not in event
        assert result["rejected"].get("balance", 0) == 0
    else:
        assert event["skip"] == "Insufficient balance"
        assert "opening" not in event and "charges" not in event and "reserve" not in event
        assert "closing" not in event and "bps" not in event and "spread_source" not in event
        assert result["rejected"]["balance"] == 1


@pytest.mark.parametrize("delta,executed", [(0, True), (-1, False)])
def test_agent_entries_resolve_exact_funding_and_one_unit_short(delta, executed):
    bars = [
        (i * agent_replay.MINUTE, 100_000, 100_010, 99_990, 100_050, 10)
        for i in range(10)
    ]
    session = dict(venue="FX", symbol="EURUSD", scale=100_000, bars=bars)
    result = dict(signals=[], rejected=Counter(), horizon=5, overlapping=0, cooling=0)
    key = agent_entries.agent_pairs.PAIRS[0][0]
    batches = defaultdict(list)
    at = bars[0][0] + agent_replay.MINUTE
    batches[at].append((key, session, 0, "BUY", {}, result, {}))
    # notional = 100_000 * 1000 * 100 // 100_000 = 100_000, fallback reserve = 8 + 10 = 18 => required 100_018.
    settings = dict(quantity=1000, capital=100_018 + delta, override=None)
    agent_entries._resolve(batches, settings)
    event, = result["signals"]
    if executed:
        assert "opening" in event and "skip" not in event
        assert result["rejected"]["balance"] == 0
    else:
        assert event["skip"] == "Insufficient balance"
        assert "opening" not in event and "charges" not in event and "reserve" not in event
        assert "closing" not in event and "bps" not in event and "spread_source" not in event
        assert result["rejected"]["balance"] == 1


@pytest.mark.parametrize("qty,expected_spread,expected_comm", [
    (0, 0, 0),
    (1, 1, 2),
    (999, 1, 8),
    (1000, 1, 8),
    (1001, 2, 8),
])
def test_agent_charges_fx_spread_ceiling_and_units(qty, expected_spread, expected_comm):
    got = agent_charges.costs("FX", "BUY", 100_000, 100_010, qty, entry_spread=1, exit_spread=99)
    assert got == dict(commission=expected_comm, spread=expected_spread)


@pytest.mark.parametrize("qty,expected_spread", [
    (0, 0),
    (1, 1),
    (999, 10),
    (1000, 10),
    (1001, 11),
])
def test_agent_charges_fx_default_one_pip_ceiling(qty, expected_spread):
    got = agent_charges.costs("FX", "SELL", 100_000, 100_010, qty, entry_spread=1, exit_spread=None)
    assert got["spread"] == expected_spread


@pytest.mark.parametrize("bad_qty", [-1, -1000, 1.5, True, False, "1000", None])
def test_agent_charges_rejects_invalid_quantity(bad_qty):
    with pytest.raises(ValueError, match="quantity"):
        agent_charges.costs("FX", "BUY", 100_000, 100_010, bad_qty, entry_spread=1)


@pytest.mark.parametrize("bad_spread", [-1, -10, 1.5, True, False, "10"])
def test_agent_charges_rejects_invalid_spread(bad_spread):
    with pytest.raises(ValueError, match="spread"):
        agent_charges.costs("FX", "BUY", 100_000, 100_010, 1000, entry_spread=bad_spread)
    with pytest.raises(ValueError, match="exit_spread"):
        agent_charges.costs("FX", "BUY", 100_000, 100_010, 1000, entry_spread=1, exit_spread=bad_spread)
    with pytest.raises(ValueError, match="entry_spread"):
        agent_charges.costs("FX", "SELL", 100_000, 100_010, 1000, entry_spread=bad_spread, exit_spread=1)


@pytest.mark.parametrize("qty", [0, 1, 999, 1000, 1001])
def test_agent_charges_zero_spread(qty):
    assert agent_charges.costs("FX", "BUY", 100_000, 100_010, qty, entry_spread=0, exit_spread=0)["spread"] == 0
