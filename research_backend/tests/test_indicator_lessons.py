"""Exercise the same chart entry point as the UI using invented candle series only."""
from datetime import UTC, datetime
from graphlib import TopologicalSorter
import json
from pathlib import Path

import pytest

from research_backend.app import indicator_engine as chart, indicator_lessons


def inventory():
    with Path(chart.__file__).with_name("method_index.jsonl").open(encoding="utf-8") as stream:
        sources = json.loads(next(stream))["sources"]
        return {row["id"].split(".", 1)[1]: dict(row, source_digest=sources[row["source"]])
                for row in map(json.loads, stream) if row["id"].startswith("indicator.")}


RECORDS = inventory()


def demo(key):
    return indicator_lessons.lesson(RECORDS[key])["demo"]


def test_every_indicator_has_a_distinct_guide_for_the_actual_default():
    definitions = {item["id"]: item for item in chart.catalog()}
    assert len(definitions) == 28
    assert RECORDS.keys() == definitions.keys()
    questions = set()
    dependencies = {}
    for key, spec in definitions.items():
        record = RECORDS[key]
        # The public JSON turns tuple-valued CRT frame combinations into arrays.
        assert record["settings"] == json.loads(json.dumps(spec))
        guide = indicator_lessons.lesson(record)
        dependencies[record["id"]] = guide["prerequisites"]
        assert guide["source"] == record["source"] and guide["market"] == record["market"]
        for field in ("summary", "rule", "example", "near_miss", "limits", "live", "aliases", "prerequisites"):
            assert guide[field]
        exercise = guide["demo"]
        assert exercise["unit"] == spec["unit"]
        assert exercise["pass_text"] == guide["example"]
        assert exercise["fail_text"] == guide["near_miss"]
        assert exercise["correct"] != exercise["incorrect"] and exercise["explain"]
        assert len(exercise["steps"]) == 3 and all(exercise["steps"])
        assert 1 <= len(exercise["inputs"]) <= 10
        assert all(value["label"] and value["value"] for value in exercise["inputs"])
        questions.add(exercise["check"])
        exercise["steps"].clear()
        assert len(demo(key)["steps"]) == 3
    assert len(questions) == len(RECORDS)
    assert set(TopologicalSorter(dependencies).static_order()) == set(dependencies) | {"data.ohlc"}
    for name in ("indicator.unreviewed", "strategy.sma"):
        assert indicator_lessons.lesson({"id": name}) is None


def utc(day="2026-07-06", hour=0):
    return int(datetime.fromisoformat(day).replace(hour=hour, tzinfo=UTC).timestamp())


def run(key, bars, *, frame="M1", start=utc(), delay=0, cutoff=None, **spec):
    step = chart.FRAME_MIN[frame] * 60
    candles = []
    for i, bar in enumerate(bars):
        if bar is None:
            continue
        opened, high, low, close = bar if isinstance(bar, tuple) else (bar, bar + 1, bar - 1, bar)
        candles.append(dict(time=start+i*step, open=opened, high=high, low=low, close=close))
    end = start + len(bars)*step
    candles[-1]["available_at"] = end + delay
    request = chart.Evaluation(source="DEMO", symbol="EURUSD", timeframe=frame, price_basis="SIMULATED",
                               cutoff=end + delay if cutoff is None else cutoff,
                               candles=candles, indicators=[chart.IndicatorSpec(id=key, **spec)])
    return chart.evaluate(request)["results"][0]


def values(key, bars):
    result = run(key, bars)
    return {name: points[-1]["value"] for name, points in result["series"].items() if points}


def strength(gain, loss):
    closes = [100]
    for _ in range(7):
        closes.extend([closes[-1]+gain, closes[-1]+gain-loss])
    return closes


def stochastic(last):
    return [(100, 110, 90, c) for c in [100]*13 + [95, 100, last]]


# Candle sequences and expected values are independent of the chart implementation.
# Each second sequence exercises the changed condition in the blind question.
CASES = {
    "sma": ([100]*19+[120], {"SMA": 101}, [100]*19+[140], "SMA", 102),
    "ema": ([100]*20+[121], {"EMA": 102}, [100]*20+[110.5], "EMA", 101),
    "wma": ([100]*19+[121], {"WMA": 102}, [121]+[100]*19, "WMA", 100.1),
    "bollinger": ([99]*10+[101]*10, {"Lower": 98, "Basis": 100, "Upper": 102},
                  [98]*10+[102]*10, "Upper", 104),
    "donchian": ([(100, 103, 97, 100)]+[(100, 103, 99, 100)]*18+[(100, 105, 99, 100)],
                 {"Lower": 97, "Upper": 105},
                 [(100, 103, 97, 100)]+[(100, 103, 99, 100)]*18+[(100, 105, 99, 100), 101], "Lower", 99),
    "atr": ([100]*14+[115], {"ATR": 3}, [100]*15, "ATR", 2),
    "natr": ([(200, 202, 198, 200)]*14, {"NATR": 2}, [(400, 402, 398, 400)]*14, "NATR", 1),
    "roc": ([100]*12+[108], {"ROC": 8}, [108]+[100]*12, "ROC", -7.41),
    "rsi": (strength(3, 1), {"RSI": 75}, strength(1, 3), "RSI", 25),
    "macd": (list(range(100, 134)), {"MACD": 7, "Signal": 7, "Histogram": 0},
             list(range(133, 99, -1)), "MACD", -7),
    "adx": (list(range(100, 128)), {"ADX": 100, "+DI": 50, "-DI": 0},
            list(range(127, 99, -1)), "-DI", 50),
    "stochastic": (stochastic(105), {"%K": 75, "%D": 50}, stochastic(110), "%D", 58.33),
    "stochrsi": (list(range(100, 129))+[127], {"%K": 0, "%D": 100/3}, list(range(100, 130)), "%D", 50),
    "cci": ([99]*10+[101]*10, {"CCI": 200/3}, [101]*10+[99]*10, "CCI", -66.67),
    "keltner": ([100]*20, {"Lower": 96, "Basis": 100, "Upper": 104},
                [(100, 102, 98, 100)]*20, "Lower", 92),
    "supertrend": ([100]*10+[106], {"SuperTrend": 106}, [100]*10+[(106, 107, 105, 107)], "SuperTrend", 98.5),
}


@pytest.mark.parametrize("key", CASES)
def test_chart_values_warmup_and_blind_answer(key):
    bars, expected, variant, field, answer = CASES[key]
    assert values(key, bars) == pytest.approx(expected)
    warmup = RECORDS[key]["settings"]["warmup_bars"]
    before = run(key, bars[:warmup], delay=2, cutoff=utc()+warmup*60+1)
    assert "INSUFFICIENT_WARMUP" in before["warnings"]
    assert any(not points for points in before["series"].values())
    ready = run(key, bars[:warmup], delay=2)
    assert "INSUFFICIENT_WARMUP" not in ready["warnings"]
    assert all(points[-1]["available_at"] == utc()+warmup*60+2 for points in ready["series"].values())
    assert round(values(key, variant)[field], 2) == answer
    label = f"{answer:g}".replace("-", "−") + ("%" if key in ("natr", "roc") else "")
    assert demo(key)["correct"] == ("−DI" if key == "adx" else label)


def test_partial_outputs_and_zero_denominators():
    assert values("macd", list(range(100, 126))) == {"MACD": 7}
    assert values("adx", list(range(100, 115))) == {"+DI": 50, "-DI": 0}
    assert values("stochrsi", list(range(100, 128))) == {"%K": 50}
    assert values("stochastic", stochastic(105)[:14]) == {"%K": 25}
    assert values("rsi", [100]*15) == {"RSI": 50}
    assert values("cci", [99]*20) == {"CCI": 0}
    assert values("bollinger", [100]*20) == {"Basis": 100, "Upper": 100, "Lower": 100}
    assert values("stochastic", [(100, 100, 100, 100)]*16) == {"%K": 50, "%D": 50}


PIVOT = [99, 100, 101, 104, 101, 100, (99, 100, 96, 98)]
BREAK = (100, 107, 99, 106)


def test_swing_confirmation_and_tie():
    start = utc(hour=9)
    points = run("swings", PIVOT, start=start)["series"]["Swing high"]
    assert points == [dict(value=105, time=start+360, pivot_time=start+180, available_at=start+420,
                           status="confirmed")]
    assert not run("swings", PIVOT, start=start, cutoff=start+419)["series"]["Swing high"]
    assert not run("swings", PIVOT[:-1]+[104])["series"]["Swing high"]
    assert demo("swings")["correct"] == "No swing high"


def test_close_break_and_order_block_default_geometry():
    bars = PIVOT + [BREAK]
    inputs = {row["label"]: row["value"] for row in demo("order_blocks")["inputs"]}
    pivot, = run("swings", PIVOT)["series"]["Swing high"]
    bar = (pivot["pivot_time"]-utc())//60+1
    confirmation = (pivot["available_at"]-utc())//60
    assert inputs[f"Bar {bar} pivot high, confirmed at bar {confirmation} close"] == f"{pivot['value']:g}"
    assert "high 100" in inputs[f"Last down candle, bar {confirmation}"]
    assert not run("order_blocks", PIVOT)["ob_formations"]
    result = run("market_structure", bars)
    event, = result["breaks"]
    assert (event["type"], event["break_price"], event["available_at"]) == ("BOS", 106, utc()+480)
    zone, = run("order_blocks", bars)["ob_formations"]
    assert (zone["lower"], zone["upper"], zone["candidate_time"]) == (96, 100, utc()+360)
    assert zone["first_visibility_time"] == utc()+480
    for close in (104, 105):
        touch = PIVOT + [(100, 107, 99, close)]
        assert not run("market_structure", touch)["breaks"]
        assert not run("order_blocks", touch)["ob_formations"]
    body, = run("order_blocks", bars, ob={"geometry": "body"})["ob_formations"]
    assert demo("order_blocks")["correct"] == f"{body['lower']:g} to {body['upper']:g}"
    assert demo("market_structure")["correct"] == "0"


def test_two_high_pool_needs_a_reclaim():
    series = [99]*3 + [104] + [99]*3 + [104] + [99]*3
    pools = run("liquidity_sweeps", series)["pools"]
    active, = [p for p in pools if p["state"] == "ACTIVE"]
    assert (active["upper"], active["lower"], active["activated_at"]) == (105, 105, utc()+660)
    for close, expected in [(104, "SWEPT"), (105, "SWEEP_CANDIDATE"), (106, "BROKEN")]:
        event, = run("liquidity_sweeps", series+[(104, 106, 103, close)])["sweeps"]
        assert (event["state"], event["available_at"]) == (expected, utc()+720)
    assert demo("liquidity_sweeps")["correct"] == "BROKEN"


def test_fair_value_gap_width_touch_and_mitigation():
    key = "fair_value_gap"
    bars = [100, (101, 105, 100, 104), 104]
    assert not run(key, bars, cutoff=utc()+179)["formations"]
    assert not run(key, bars[:2]+[102])["formations"]
    result = run(key, bars + [103])
    zone, = result["formations"]
    assert (zone["lower"], zone["upper"]) == (101, 103)
    assert demo(key)["correct"] == f"{result['revisions'][0]['mitigation_pct']:g}%"


def test_crt_only_after_reference_and_reclaim():
    key, start = "candle_range_theory", utc(hour=10)
    hour = [(102, 105, 100, 103)]*12
    assert not run(key, hour[:11], frame="M5", start=start)["crt_formations"]
    for high, close, state in [(102, 101, "LOW_SWEPT_RECLAIMED"), (102, 100, "LOW_SWEEP_CANDIDATE"),
                               (106, 101, "AMBIGUOUS")]:
        result = run(key, hour+[(101, high, 99, close)], frame="M5", start=start)
        assert result["crt_formations"][0]["midpoint"] == 102.5
        event, = result["crt_sweeps"]
        assert (event["state"], event["available_at"]) == (state, start+3900)
    assert demo(key)["correct"] == "AMBIGUOUS"


def test_midnight_anchor_waits_for_arrival_and_adjusts_for_summer():
    key = "midnight_open"
    opening = [(100, 103, 99, 102)]
    start = utc(hour=4)
    assert not run(key, opening, frame="M5", start=start, delay=8, cutoff=start+307)["series"]["NY midnight open"]
    point, = run(key, opening, frame="M5", start=start, delay=8)["series"]["NY midnight open"]
    assert (point["value"], point["available_at"]) == (100, start+308)
    assert not run(key, opening, frame="M5", start=start+300)["series"]["NY midnight open"]
    winter = utc("2026-01-06", 5)
    assert run(key, opening, frame="M5", start=winter)["series"]["NY midnight open"][0]["reference_start"] == winter
    assert demo(key)["correct"] == "05:00 UTC"


@pytest.mark.parametrize(("key", "frame", "reference", "next_bar", "high", "low", "variant", "answer"), [
    ("previous_day", "H1", [(100, 108, 94, 100)]*24, (100, 111, 98, 100), 108, 94, (100, 115, 98, 100), "108"),
    ("previous_week", "D1", [(96+i, 101+i, 91+i, 96+i) for i in range(7)],
     (100, 110, 90, 100), 107, 91, (100, 110, 88, 100), "91"),
])
def test_previous_period_only_on_complete_demo_schedule(key, frame, reference, next_bar, high, low, variant, answer):
    for last in (next_bar, variant):
        result = run(key, reference+[last], frame=frame)
        values = result["series"]
        assert (values["High"][0]["value"], values["Low"][0]["value"]) == (high, low)
        assert values["High"][0]["available_at"] == utc()+(len(reference)+1)*chart.FRAME_MIN[frame]*60
    assert not run(key, reference[:-1]+[None, next_bar], frame=frame)["series"]["High"]
    assert demo(key)["correct"] == answer


@pytest.mark.parametrize(("key", "hour", "winter", "answer"), [
    ("session_asia", 0, 0, "106"),
    ("session_london", 7, 8, "08:00 UTC"),
    ("session_new_york", 12, 13, "22:00 UTC"),
])
def test_window_clock_coverage_and_excluded_end(key, hour, winter, answer):
    bars = [(100, 104, 98, 100)]*8 + [(100, 106, 99, 100), (100, 110, 90, 100)]
    for start in (utc(hour=hour), utc("2026-01-06", winter)):
        result = run(key, bars, frame="H1", start=start)
        highs, lows = result["series"]["High"], result["series"]["Low"]
        assert len(highs) == 9
        assert [p["status"] for p in highs] == ["provisional"]*8 + ["confirmed"]
        assert (highs[-1]["value"], lows[-1]["value"], highs[-1]["available_at"]) == (106, 98, start+9*3600)
        assert (highs[-1]["reference_start"], highs[-1]["reference_end"]) == (start, start+9*3600)
        short = run(key, bars[:3]+[None]+bars[4:], frame="H1", start=start)
        assert "INCOMPLETE_RANGE_COVERAGE" in short["warnings"]
        assert short["series"]["High"][-1]["status"] == "provisional"
    assert demo(key)["correct"] == answer
