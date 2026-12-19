"""The synthetic chart port returns only what the local evaluator knew at each cut."""
from datetime import UTC, datetime
import json
import math
import socket
import sqlite3

import pytest

from research_backend.app import indicator_demo, indicator_engine
from test_indicator_lessons import CASES, RECORDS

DAY = int(datetime(2026, 7, 6, tzinfo=UTC).timestamp())


def draw(name, step):
    return indicator_demo.chart("indicator." + name, step)


def values(frame):
    return {s["name"]: s["points"][-1]["value"] for s in frame["series"]}


@pytest.mark.parametrize("name", RECORDS)
def test_every_cut_is_deterministic_and_decided_only_by_visible_candles(name, monkeypatch):
    real = indicator_engine.evaluate
    calls = []

    def deny(*args, **kwargs):
        raise AssertionError("External access in a synthetic example")

    def observed(request, *args, **kwargs):
        assert not args and not kwargs and not request.load_reference
        assert request.source == "DEMO" and request.price_basis == "SIMULATED"
        assert request.feed_id is request.dataset_id is None and not request.partitions
        spec, = request.indicators
        assert spec.id == name and spec.model_dump(exclude_none=True) == {"id": name}
        duration = indicator_engine.FRAME_MIN[request.timeframe]*60
        assert all(b.closed and b.time+duration <= b.available_at <= request.cutoff for b in request.candles)
        calls.append((request.cutoff, len(request.candles)))
        return real(request)

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(sqlite3, "connect", deny)
    monkeypatch.setattr(indicator_engine, "evaluate", observed)
    frames = [draw(name, step) for step in range(4)]
    assert calls == [(f["cutoff"], len(f["bars"])) for f in frames]
    assert frames == [draw(name, step) for step in range(4)]
    for frame in frames:
        assert frame.keys() == {"mode", "order_authority", "bars", "series", "markers", "cutoff", "caption"}
        assert frame["mode"] == "SYNTHETIC" and frame["order_authority"] is False
        assert json.loads(json.dumps(frame, allow_nan=False)) == frame
        assert frame["caption"].strip() and 0 < len(frame["bars"]) <= 120
        times = [b["time"] for b in frame["bars"]]
        assert times == sorted(set(times)) and times[-1] < frame["cutoff"]
        assert all(b.keys() == {"time", "open", "high", "low", "close"} and
                   0 < b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"]
                   for b in frame["bars"])
        assert len(frame["markers"]) <= 3 and len(frame["series"]) <= 3
        assert all(m.keys() == {"time", "label"} and m["time"] in times and m["label"] for m in frame["markers"])
        for series in frame["series"]:
            assert series.keys() == {"name", "points"} and series["name"] and series["points"]
            assert all(p.keys() == {"time", "value"} and p["time"] in times and math.isfinite(p["value"])
                       for p in series["points"])
    assert frames[2]["series"] or frames[2]["markers"]
    for prior, later in zip(frames, frames[1:]):
        assert prior["cutoff"] < later["cutoff"]
        assert later["bars"][:len(prior["bars"])] == prior["bars"]
        assert later["markers"][:len(prior["markers"])] == prior["markers"]
        lines = {s["name"]: s["points"] for s in later["series"]}
        for s in prior["series"]:
            assert lines[s["name"]][:len(s["points"])] == s["points"]


@pytest.mark.parametrize("name", CASES)
def test_readings_match_the_numerical_lesson_then_extend_it(name):
    bars, expected, *_ = CASES[name]
    assert not draw(name, 0)["series"]
    worked = draw(name, 2)
    assert len(worked["bars"]) == len(bars)
    assert values(worked) == pytest.approx(expected)
    assert len(draw(name, 3)["bars"]) > len(bars)


def test_partial_lines_and_confirmation_delay():
    assert values(draw("macd", 1)) == {"MACD": 7}
    assert values(draw("adx", 1)) == {"+DI": 50, "-DI": 0}
    assert values(draw("stochastic", 1)) == {"%K": 50}
    assert values(draw("stochrsi", 1)) == {"%K": 50}
    assert not draw("swings", 1)["series"]
    series, = draw("swings", 2)["series"]
    assert series == dict(name="Swing high", points=[dict(time=DAY+9*3600+6*60, value=105)])


@pytest.mark.parametrize(("name", "events"), [
    ("market_structure", [(7, "Pivot 105"), (8, "BOS 106"), (10, "Pivot 96")]),
    ("order_blocks", [(8, "Block 96–100")]),
    ("liquidity_sweeps", [(11, "Pool 105"), (12, "Swept")]),
    ("fair_value_gap", [(3, "Gap 101–103"), (4, "25% covered")]),
    ("candle_range_theory", [(12, "H1 100–105"), (13, "Low swept reclaimed")]),
])
def test_event_occurs_on_confirmation_bar_and_cannot_bleed_into_earlier_cuts(name, events):
    for stage in range(4):
        frame = draw(name, stage)
        bars = frame["bars"]
        assert frame["markers"] == [dict(time=bars[n-1]["time"], label=label) for n, label in events if n <= len(bars)]


def test_midnight_delayed_close_and_anchor_replay():
    before, waiting, arrived, later = [draw("midnight_open", i) for i in range(4)]
    assert before["bars"] == waiting["bars"] and not waiting["series"]
    assert waiting["cutoff"] == DAY+4*3600+300 and arrived["cutoff"] == waiting["cutoff"]+8
    assert values(arrived) == values(later) == {"NY midnight open": 100}
    assert arrived["bars"][-1]["close"] == 102
    assert arrived["series"][0]["points"][0]["time"] == DAY+4*3600
    later["bars"].clear()
    assert len(draw("midnight_open", 3)["bars"]) == 4


@pytest.mark.parametrize(("name", "hour"), [("session_asia", 0), ("session_london", 7), ("session_new_york", 12)])
def test_provisional_ranges_and_later_outside_wicks(name, hour):
    first, waiting, closed, later = [draw(name, i) for i in range(4)]
    assert first["bars"][0]["time"] == DAY+hour*3600
    assert "provisional" in first["caption"] and "provisional" in waiting["caption"]
    assert values(waiting) == {"High": 104, "Low": 98}
    assert values(closed) == {"High": 106, "Low": 98}
    assert later["bars"][-1]["high"] == 110 and later["series"] == closed["series"]


@pytest.mark.parametrize(("name", "high", "low"), [("previous_day", 108, 94), ("previous_week", 107, 91)])
def test_previous_period_overlay_waits_for_first_new_close(name, high, low):
    assert not draw(name, 1)["series"]
    assert values(draw(name, 2)) == values(draw(name, 3)) == {"High": high, "Low": low}


@pytest.mark.parametrize(("key", "step"), [
    ("indicator.sma", -1), ("indicator.sma", 4), ("indicator.sma", True), ("indicator.sma", "1"),
    ("indicator.sma", 2.0), ("sma", 1), ("indicator.nope", 0), ("strategy.smt", 0), (None, 2),
])
def test_fixed_public_inputs_only(key, step):
    with pytest.raises(ValueError, match="Unknown indicator demonstration"):
        indicator_demo.chart(key, step)
