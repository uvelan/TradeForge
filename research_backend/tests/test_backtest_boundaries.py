from decimal import Decimal
from hashlib import sha256
import json

import pytest

from research_backend.app.backtest import breakout_backtest
from research_backend.app.tick_replay import replay_breakout


def breakout_candles(signal_index):
    candles = [
        {"time": index * 60, "open": 100, "high": 101, "low": 99.5, "close": 100}
        for index in range(25)
    ]
    candles[signal_index - 1]["low"] = 99
    candles[signal_index].update(high=104, close=103)
    return candles


@pytest.mark.parametrize("signal_index", [1, 12])
def test_ohlc_uses_first_signal_and_last_complete_window(signal_index):
    candles = breakout_candles(signal_index)
    expiry_index = signal_index + 12
    candles[expiry_index]["close"] = 100.5
    if expiry_index + 1 < len(candles):
        candles[expiry_index + 1].update(high=103, low=98)

    result = breakout_backtest(candles)
    trade, = result["trades"]
    assert trade["entry_time"] == (signal_index + 1) * 60
    assert trade["exit_time"] == expiry_index * 60
    assert trade["result_r"] == 0.5
    assert result["ambiguous_excluded"] == 0


def test_ohlc_does_not_simulate_an_incomplete_holding_window():
    assert breakout_backtest(breakout_candles(13))["eligible_signals"] == 0


@pytest.mark.parametrize("signal_index", [1, 23])
def test_tick_uses_first_signal_and_last_available_entry(signal_index):
    candles = breakout_candles(signal_index)
    entry_ms = (signal_index + 1) * 60_000
    quotes = [
        {"time_ms": entry_ms, "source_order": 0, "bid_units": 100, "ask_units": 101, "scale": 1},
        {"time_ms": entry_ms + 1, "source_order": 1, "bid_units": 105, "ask_units": 106, "scale": 1},
    ]

    trade, = replay_breakout(
        candles, quotes, 60, 2, slip_bps=Decimal(0), commission_bps=Decimal(0)
    )["trades"]
    assert trade["entry_time_ms"] == entry_ms
    assert trade["exit_source_order"] == 1
    assert trade["exit_reason"] == "TARGET"


def test_new_snapshot_uses_corrected_engine_without_rewriting_legacy_runs(client, monkeypatch):
    from research_backend.app import main
    from research_backend.app.db import transaction

    candles = breakout_candles(1)
    monkeypatch.setattr(main, "market_candles", lambda *args, **kwargs: dict(
        candles=candles, source="DEMO", synthetic=True,
    ))
    previous = {"schema_version": 1, "engine_version": 1, "result": {"trades": [], "count": 0}}
    payload = json.dumps(previous, sort_keys=True, separators=(",", ":"))
    legacy_id = sha256(payload.encode()).hexdigest()
    with transaction() as db:
        db.execute("INSERT INTO backtest_runs VALUES (?, ?, ?, ?)",
                   (legacy_id, "{}", payload, "2025-01-01T00:00:00Z"))

    response = client.post("/api/backtest/runs", json={})
    assert response.status_code == 201
    new = response.json()
    assert new["engine_version"] == 2 and new["result"]["count"] == 1
    assert client.post("/api/backtest/runs", json={}).json()["id"] == new["id"]
    assert client.get(f"/api/backtest/runs/{new['id']}").json() == new
    assert client.get(f"/api/backtest/runs/{legacy_id}").json() == {
        "id": legacy_id, "created_at": "2025-01-01T00:00:00Z", **previous,
    }


def _repeating_one_third_r_candles(count, *, include_ambiguous=False):
    candles = []
    for k in range(count):
        base = k * 3
        candles.append({"time": base * 60, "open": 100.0, "high": 100.5, "low": 97.0, "close": 100.0})
        candles.append({"time": (base + 1) * 60, "open": 100.0, "high": 101.0, "low": 97.0, "close": 101.0})
        candles.append({"time": (base + 2) * 60, "open": 100.0, "high": 101.5, "low": 98.0, "close": 101.0})
    if include_ambiguous:
        base = count * 3
        candles.append({"time": base * 60, "open": 100.0, "high": 100.5, "low": 97.0, "close": 100.0})
        candles.append({"time": (base + 1) * 60, "open": 100.0, "high": 101.0, "low": 97.0, "close": 101.0})
        candles.append({"time": (base + 2) * 60, "open": 100.0, "high": 107.0, "low": 96.0, "close": 101.0})
    return candles


def test_backtest_accumulates_unrounded_results_before_rounding():
    # 10 trades each with raw result 1/3 R (rounded individually to 0.3333; sum of rounded = 3.333).
    clean = breakout_backtest(_repeating_one_third_r_candles(10), target_r=2.0, max_bars=1)
    assert clean["count"] == 10 and clean["ambiguous_excluded"] == 0
    assert all(t["result_r"] == 0.3333 for t in clean["trades"])
    assert clean["total_r"] == 3.3333
    assert clean["expectancy_r"] == 0.3333
    assert clean["expectancy_bounds_r"] == {"worst": 0.3333, "best": 0.3333}

    # With 1 ambiguous trade: eligible=11, total=10/3.
    ambig = breakout_backtest(_repeating_one_third_r_candles(10, include_ambiguous=True), target_r=2.0, max_bars=1)
    assert ambig["eligible_signals"] == 11 and ambig["ambiguous_excluded"] == 1
    assert ambig["total_r"] is None and ambig["expectancy_r"] is None
    assert ambig["expectancy_bounds_r"] == {
        "worst": round((10 / 3 - 1) / 11, 4),
        "best": round((10 / 3 + 2) / 11, 4),
    }

    # Tiny positive trades rounding individually to 0.0 R must still accumulate raw total and win count.
    tiny = []
    for k in range(10):
        base = k * 3
        tiny.append({"time": base * 60, "open": 10000.0, "high": 10000.5, "low": 7500.0, "close": 10000.0})
        tiny.append({"time": (base + 1) * 60, "open": 10000.0, "high": 10001.0, "low": 7500.0, "close": 10001.0})
        tiny.append({"time": (base + 2) * 60, "open": 10000.0, "high": 10001.5, "low": 9999.0, "close": 10000.1})
    result = breakout_backtest(tiny, target_r=2.0, max_bars=1)
    assert result["count"] == 10
    assert all(t["result_r"] == 0.0 for t in result["trades"])
    assert result["win_rate"] == 100.0
    assert result["total_r"] == 0.0004

