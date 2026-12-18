from datetime import timedelta

import numpy as np
import pytest

from research_backend.app.midnight_continuation import Observation
from research_backend.app.midnight_liquidity import execution_label, liquidity, recent_reach
from research_backend.app.midnight_rejection_learning import touch_forecasts
from research_backend.tests.test_midnight_adaptive import CFG, DAY, DECISION
from scripts.midnight_liquidity import read_quotes

T = DECISION * 1000
PLAN = dict(risk=20, entry=100)


def ticks(*rows):
    return np.array([[T + ms, bid, ask] for ms, bid, ask in rows], dtype=np.int64)


def test_price_activity_uses_execution_side_and_no_future_data():
    q = ticks((-10000, 100, 104), (-5000, 102, 104), (0, 101, 104), (1, 98, 100))
    f = liquidity(q, DECISION, "long", PLAN, CFG)
    assert f == liquidity(q[:-1], DECISION, "long", PLAN, CFG)
    assert f["distance"] == 4 and f["movement"] == 0 and f["seconds"] == 3
    assert liquidity(q, DECISION, "short", PLAN, CFG)["movement"] == pytest.approx(5**0.5)


def test_heartbeat_and_vetoed_touches_do_not_create_fill_labels():
    q = ticks((0, 101, 104), (5001, 99, 100), (180000, 101, 102))
    label = execution_label(q, DECISION, "long", PLAN, CFG)
    assert label["reason"] == "stale" and label["blocked_touch"]
    q[1, 0] -= 1
    assert execution_label(q, DECISION, "long", PLAN, CFG)["reason"] == "touch"
    q[1, 1] = 94
    assert execution_label(q, DECISION, "long", PLAN, CFG)["reason"] == "spread"


def test_bid_only_and_horizon_censoring():
    q = ticks((0, 101, 104), (100, 100, 102), (180000, 99, 100))
    label = execution_label(q, DECISION, "long", PLAN, CFG)
    assert label["bid_only"] and not label["blocked_touch"]
    assert label["reason"] == "stale"
    with pytest.raises(ValueError):
        execution_label(q[:-1], DECISION, "long", PLAN, CFG)


def test_short_uses_bid_and_no_crossing_at_exclusive_end():
    q = ticks(*[(ms, 99, 101) for ms in range(0, 180000, 5000)], (180000, 100, 101))
    assert execution_label(q, DECISION, "short", PLAN, CFG)["reason"] == "untouched"
    q[1, 1] = 100
    assert execution_label(q, DECISION, "short", PLAN, CFG)["reason"] == "touch"


def test_movement_forecast_ignores_same_day_and_future_labels():
    population, flow = [], {}
    for i in range(32):
        d, t = str(DAY + timedelta(days=i)), DECISION + i * 86400
        hit = i % 2 == 0
        population.append(Observation(d, t, t + 180, [0.2]*9, hit, True if hit else None))
        flow[t] = dict(distance=8, seconds=90, movement=25 if hit else 3, gaps=1 if hit else 6)
    target = vars(population[-2])
    high, = touch_forecasts(population, [target], flow=flow)
    assert [high] == touch_forecasts(population[:-2], [target], flow=flow)
    flow[target["decision"]] = flow[population[1].decision]
    low, = touch_forecasts(population, [target], flow=flow)
    assert high > low


def test_changed_archive_fails_before_parsing(tmp_path):
    (tmp_path / "day.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed tick archive"):
        read_quotes(tmp_path, {"file": "day.parquet", "sha256": "0"*64})


def hour(*changes):
    prices = {ms: (102, 104) for ms in range(-3600000, 1, 5000)}
    prices.update({ms: (bid, ask) for ms, bid, ask in changes})
    return ticks(*[(ms, *prices[ms]) for ms in sorted(prices)])


def test_reach_uses_executable_side_and_only_completed_windows():
    q = hour((-179000, 99, 103), (-178000, 98, 100), (1, 80, 81))
    result = recent_reach(q, DECISION, "long", PLAN, CFG)
    assert result == recent_reach(q[:-1], DECISION, "long", PLAN, CFG)
    assert result == dict(rate=1/20, mean_points=4/20)
    # Bid alone cannot reach a buy. For a sell the bid must rise.
    assert recent_reach(hour((-179000, 99, 103)), DECISION, "long", PLAN, CFG)["rate"] == 0
    assert recent_reach(hour((-179000, 104, 106)), DECISION, "short",
                        dict(PLAN, entry=104), CFG)["rate"] == 1/20


def test_reach_never_resumes_after_spread_or_stale_quote():
    q = hour((-179000, 92, 100), (-178000, 97, 99))
    assert recent_reach(q, DECISION, "long", PLAN, CFG)["rate"] == 0
    q = hour((-175000, 98, 100))
    assert recent_reach(q, DECISION, "long", PLAN, CFG)["rate"] == 1/20
    q[q[:, 0] == T - 175000, 0] += 1
    assert recent_reach(q, DECISION, "long", PLAN, CFG)["rate"] == 0
    with pytest.raises(ValueError):
        recent_reach(q[1:], DECISION, "long", PLAN, CFG)
