"""Synthetic raw replay. Optional real-engine tests use an explicitly isolated Python."""

import os
from pathlib import Path

import pytest

from research_backend.app.markets import research_lab
from scripts.research_lean import cases, fixture, run
from scripts.research_nautilus import M, Session

WORKER = Path(__file__).resolve().parents[2] / "scripts/research_nautilus.py"


def projected(job):
    book = Session(job)
    if job["closed"]:
        return []
    for bar in job["bars"]:
        close = bar[0] + M
        qty = book.advance(close, bar)
        if qty:
            book.filled(close, qty, bar[4])
    book.advance(job["end"])
    return book.rows


def test_raw_signal_matches_the_native_feature_convention_and_hand_calculation():
    job = fixture()
    rows = projected(job)
    assert len(rows) == 2
    for row, n in zip(rows, [30, 60]):
        expected = research_lab.features(job["bars"], n)
        assert expected["volume_ratio"] == 1.2
        assert (row["cutoff_ms"], row["side"]) == (expected["at"], expected["side"])
        assert row["entry_ms"] == row["cutoff_ms"] + M and row["exit_ms"] == row["entry_ms"] + 15 * M
        assert row["signal"] == "SIGNAL" and row["quantity"] == 1
    assert [(r["side"], r["price"], r["exit_price"], r["fee"], r["balance"]) for r in rows] == [
        ("BUY", 10013, 10030, 4, 10000013), ("SELL", 9988, 9973, 4, 10000024)]


def test_missing_windows_and_liquidity_do_not_move_the_clock():
    results = {name: projected(job) for name, job in cases()}
    assert results["gap"][0]["signal"] == "MINUTE_GAPS"
    assert results["gap"][1]["cutoff_ms"] == results["breakouts"][1]["cutoff_ms"]
    assert results["thin"][0]["signal"] == "PARTICIPATION_LIMIT"
    assert results["zero_volume"][0]["state"] == results["missing_entry"][0]["state"] == "NO_ENTRY"
    first, adjacent, next_window = results["missing_exit"]
    assert adjacent["signal"] == "MINUTE_GAPS"
    assert first["balance"] is None and first["state"] == "UNRESOLVED"
    assert next_window["state"] == "BLOCKED" and next_window["side"] == "SELL"
    assert results["action"][0]["signal"] == "CORPORATE_ACTION"
    assert results["fee_change"][1]["balance"] == 10000020
    assert len(results["short"]) == 1 and not projected(fixture(minutes=60))
    assert results["holiday"] == []


def test_no_schedule_injection_or_partial_execution():
    job = fixture()
    with pytest.raises(ValueError):
        Session(dict(job, orders={}))
    with pytest.raises(ValueError):
        Session(dict(job, fees=job["fees"] * 2))
    book = Session(job)
    for bar in job["bars"][:31]:
        book.advance(bar[0] + M, bar)
    with pytest.raises(ValueError):
        book.filled(job["start"] + 32 * M, 1, 10013)
    with pytest.raises(ValueError):
        book.filled(job["start"] + 31 * M, 0, 10013)


@pytest.mark.skipif(not os.getenv("TF_NAUT_PYTHON"), reason="Set TF_NAUT_PYTHON for the isolated Nautilus worker")
def test_real_nautilus_bar_events_and_market_fills():
    for _, job in cases():
        actual = run([os.environ["TF_NAUT_PYTHON"], "-I", WORKER], job)
        assert actual["engine"] == "NautilusTrader" and actual["rows"] == projected(job)
