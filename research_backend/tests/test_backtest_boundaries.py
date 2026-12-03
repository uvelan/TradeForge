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

