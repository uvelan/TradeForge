"""Small, deterministic replays for the public indicator lessons.

The only inputs to the chart engine are the synthetic candles below. Candle
times are UTC opens. Mark events on the bar that made them visible, never
on the earlier pivot, block source or higher-frame opening candle.
"""
from dataclasses import dataclass
from datetime import UTC, datetime

from . import indicator_engine as engine


_DAY = int(datetime(2026, 7, 6, tzinfo=UTC).timestamp())
_HOUR = 3600
_Candle = tuple[float, float, float, float]


@dataclass(frozen=True)
class _Replay:
    rows: tuple[float | _Candle, ...]
    # Seconds relative to the first open. Each cutoff is inclusive.
    cuts: tuple[int, int, int, int]
    frame: str = "M1"
    start: int = _DAY
    notes: tuple[str, ...] = ()
    delay: tuple[int, int] | None = None  # zero-based candle index and seconds


def _minutes(values, after, *, first=None, hour=0, notes=()):
    """Bar counts for setup, last incomplete window, worked example and follow-up."""
    n = len(values)
    return _Replay(tuple(values + after), ((first or n//2)*60, (n-1)*60, n*60, (n+len(after))*60),
                   start=_DAY + hour*_HOUR, notes=notes)


def _rsi_closes():
    closes = [100]
    for _ in range(7):
        closes.extend([closes[-1]+3, closes[-1]+2])
    return closes


def _session(hour):
    rows = ((100, 104, 98, 100),)*8 + ((100, 106, 99, 105), (105, 110, 90, 108))
    return _Replay(rows, (3*_HOUR, 8*_HOUR, 9*_HOUR, 10*_HOUR), "H1", _DAY+hour*_HOUR, (
        "The first three hours give a provisional range.",
        "Eight hours are complete. The range remains provisional.",
        "The ninth close confirms full coverage. Earlier points are provisional.",
        "The next candle falls outside the completed session. Its wicks cannot extend the range.",
    ))


_PIVOT = [99, 100, 101, 104, 101, 100, (99, 100, 96, 98)]
_BREAK = (100, 107, 99, 106)
_REPLAYS = {
    "sma": _minutes([100]*19 + [120], [115, 110, 105]),
    "ema": _minutes([100]*20 + [121], [118, 112, 105]),
    "wma": _minutes([100]*19 + [121], [115, 109, 103]),
    "bollinger": _minutes([99]*10 + [101]*10, [102, 103, 102, 100]),
    "donchian": _minutes([(100, 103, 97, 100)] + [(100, 103, 99, 100)]*18 + [(100, 105, 99, 100)],
                         [97, 99, 102]),
    "atr": _minutes([100]*14 + [115], [114, 112, 113]),
    "natr": _minutes([(200, 202, 198, 200)]*14, [202, 205, 210]),
    "roc": _minutes([100]*12 + [108], [106, 102, 98]),
    "rsi": _minutes(_rsi_closes(), [112, 110, 113]),
    "macd": _minutes(list(range(100, 134)), [132, 130, 127, 125, 124], first=25),
    "adx": _minutes(list(range(100, 128)), [126, 124, 125, 122], first=14),
    "stochastic": _minutes([(100, 110, 90, p) for p in [100]*13 + [95, 100, 105]],
                           [103, 99, 96], first=13),
    "stochrsi": _minutes(list(range(100, 129)) + [127], [126, 125, 128], first=27),
    "cci": _minutes([99]*10 + [101]*10, [102, 103, 100, 99]),
    "keltner": _minutes([100]*20, [101, 104, 106, 107]),
    "supertrend": _minutes([100]*10 + [106], [108, 111, 114]),
    "swings": _minutes(_PIVOT, [101, 102], hour=9, first=4, notes=(
        "The fourth candle has the highest wick so far. Its right neighbors are unknown.",
        "Only two neighbors have closed to the right of bar 4.",
        "Bar 7 confirms the earlier high at 09:07 UTC. The point sits on the confirming bar.",
        "The confirmed high stays on bar 7 as two more candles arrive.",
    )),
    "market_structure": _minutes(_PIVOT + [_BREAK], [105, 104], first=4, notes=(
        "The possible swing high still needs three bars on its right.",
        "The high is confirmed. No later close has broken it yet.",
        "The eighth close confirms a bullish break of structure.",
        "Bar 10 confirms the low from bar 7. The earlier break stays on bar 8.",
    )),
    "order_blocks": _minutes(_PIVOT + [_BREAK], [105, 104], first=4, notes=(
        "The swing high is still forming.",
        "Bar 7 is a down candle. A qualifying break has yet to arrive.",
        "The eighth close makes the earlier down candle visible as a bullish block.",
        "Two more candles stay above the marked block.",
    )),
    "liquidity_sweeps": _minutes([99]*3 + [104] + [99]*3 + [104] + [99]*3 + [(104, 106, 103, 104)],
                                [102, 101], first=7, notes=(
        "One confirmed high is insufficient to activate a pool.",
        "The second confirmed touch activates the high-side pool.",
        "The next wick crosses the pool and the close returns below it.",
        "The sweep remains in the event history after the pool leaves the active list.",
    )),
    "fair_value_gap": _minutes([100, (101, 105, 100, 104), 104], [(104, 105, 102.5, 103)], notes=(
        "Read the first candle’s high.",
        "Two closed candles cannot establish a three-bar gap.",
        "The third low is above the first high. The bullish gap is now visible.",
        "A further wick reaches 102.5. The marked percentage measures penetration of the gap.",
    )),
    "candle_range_theory": _Replay(
        ((102, 105, 100, 103),)*12 + ((101, 102, 99, 101), (101, 102, 100.5, 101.5)),
        (1800, 3600, 3900, 4200), "M5", _DAY+10*_HOUR, (
            "Six M5 candles cover only half the reference hour.",
            "The twelfth candle completes the reference. No later sweep is known.",
            "The next completed candle sweeps the low and closes inside the hour’s range.",
            "One more M5 close leaves the reclaim in the historical record.",
        )),
    "midnight_open": _Replay(
        ((99, 100, 98, 99), (100, 103, 99, 102), (102, 104, 101, 103), (103, 105, 101, 104)),
        (300, 600, 608, 1200), "M5", _DAY+4*_HOUR-300, (
            "The 03:55 UTC bar precedes New York midnight. No earlier midnight anchor was supplied.",
            "The midnight bar has closed but its receipt is still pending.",
            "The eight-second delay has elapsed. The line uses the opening price.",
            "Two later closes move away from the original midnight open.",
        ), delay=(1, 8)),
    "previous_day": _Replay(
        ((100, 108, 94, 100),)*24 + ((100, 111, 98, 109), (109, 112, 103, 105)),
        (12*_HOUR, 24*_HOUR, 25*_HOUR, 26*_HOUR), "H1", _DAY, (
            "Only twelve hourly candles are known on this continuous demo calendar.",
            "Monday has ended. The first Tuesday candle still needs to close for an overlay point.",
            "Tuesday’s first closed hour displays the prior UTC day’s levels.",
            "Tuesday’s next high cannot revise the completed Monday range.",
        )),
    "previous_week": _Replay(
        tuple((96+i, 101+i, 91+i, 96+i) for i in range(7)) + ((100, 110, 90, 100), (100, 108, 92, 103)),
        (3*86400, 7*86400, 8*86400, 9*86400), "D1", _DAY, (
            "Three daily bars are available on this continuous demo calendar.",
            "The week has closed. The new week has no completed display candle yet.",
            "Monday’s close supplies the first point carrying the previous week’s extremes.",
            "The same prior-week levels remain visible on Tuesday.",
        )),
    "session_asia": _session(0),
    "session_london": _session(7),
    "session_new_york": _session(12),
}


def _candles(replay, cutoff):
    seconds = engine.FRAME_MIN[replay.frame]*60
    result = []
    for i, row in enumerate(replay.rows):
        time = replay.start + i*seconds
        available = time + seconds
        if replay.delay and replay.delay[0] == i:
            available += replay.delay[1]
        if available > cutoff:
            break
        if isinstance(row, tuple):
            opened, high, low, close = row
        else:
            close, high, low = row, row+1, row-1
            previous = result[-1].close if result else row
            opened = min(high, max(low, previous))
        result.append(engine.EvidenceBar(time=time, open=opened, high=high, low=low, close=close,
                                         available_at=available))
    return result


def _markers(name, result, times):
    markers = []

    def add(event, label):
        # Every event in these fixtures is published by a single completed input.
        time = times.get(event["available_at"])
        if time is not None:
            markers.append(dict(time=time, label=label))

    if name == "market_structure":
        for event in result["pivots"]:
            add(event, f"Pivot {event['price']:g}")
        for event in result["breaks"]:
            add(event, f"{event['type']} {event['break_price']:g}")
    elif name == "order_blocks":
        for event in result["ob_formations"]:
            add(event, f"Block {event['lower']:g}–{event['upper']:g}")
    elif name == "liquidity_sweeps":
        for event in result["pools"]:
            if event["state"] == "ACTIVE":
                add(event, f"Pool {event['upper']:g}")
        for event in result["sweeps"]:
            add(event, event["state"].title())
    elif name == "fair_value_gap":
        for event in result["formations"]:
            add(event, f"Gap {event['lower']:g}–{event['upper']:g}")
        for event in result["revisions"]:
            add(event, f"{event['mitigation_pct']:g}% covered")
    elif name == "candle_range_theory":
        for event in result["crt_formations"]:
            add(event, f"H1 {event['low']:g}–{event['high']:g}")
        for event in result["crt_sweeps"]:
            add(event, event["state"].replace("_", " ").capitalize())
    return sorted(markers, key=lambda m: m["time"])


def chart(key: str, step: int) -> dict:
    """Evaluate the public lesson at a fixed cutoff. No adaptive or caller-supplied market data."""
    if type(key) is not str or not key.startswith("indicator.") or type(step) is not int or not 0 <= step <= 3:
        raise ValueError("Unknown indicator demonstration")
    name = key.removeprefix("indicator.")
    replay = _REPLAYS.get(name)
    if replay is None:
        raise ValueError("Unknown indicator demonstration")
    cutoff = replay.start + replay.cuts[step]
    candles = _candles(replay, cutoff)
    request = engine.Evaluation(source="DEMO", symbol="EURUSD", timeframe=replay.frame,
                                price_basis="SIMULATED", cutoff=cutoff, candles=candles,
                                indicators=[engine.IndicatorSpec(id=name)])
    result = engine.evaluate(request)["results"][0]
    times = {bar.available_at: bar.time for bar in candles}
    series = []
    for label, entries in result["series"].items():
        points = [dict(time=p["time"], value=p["value"]) for p in entries if p["available_at"] <= cutoff]
        if points:
            series.append(dict(name=label, points=points))

    if replay.notes:
        caption = replay.notes[step]
    elif step < 2:
        if not series:
            caption = f"{len(candles)} bars available. The full study needs {result['warmup_bars']}."
        elif "INSUFFICIENT_WARMUP" in result["warnings"]:
            caption = f"Only some lines are ready. The full study needs {result['warmup_bars']} bars."
        else:
            caption = "The first reading is ready. The next candle will update it."
    elif step == 2:
        caption = "The last completed candle gives the worked example."
    else:
        caption = "Additional synthetic closes show how the reading changes after the example."
    return dict(bars=[bar.model_dump(include={"time", "open", "high", "low", "close"}) for bar in candles],
                series=series, markers=_markers(name, result, times), cutoff=cutoff,
                caption=f"{replay.frame} · {caption}", mode="SYNTHETIC", order_authority=False)
