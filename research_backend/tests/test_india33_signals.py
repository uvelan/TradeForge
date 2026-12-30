import json
from dataclasses import replace
from fractions import Fraction

import pytest

from research_backend.app.india33 import market as m
from research_backend.app.india33 import signals as s
from research_backend.app.india33 import signals_demo as demo
from research_backend.app.india33 import signals_replay as replay
from research_backend.app.india33 import signals_screen as screen


def test_first_ask_not_best_ask():
    order = s.Opening(1000, 10, 2000, 9500, 10200, 10100)
    expensive = m.example(1010, ask=10400)
    cheap = m.example(1020, ask=10100)
    listing = cheap.listing
    with pytest.raises(ValueError, match="range"):
        order.first([(expensive, 1013), (cheap, 1023)], listing, 1, 1023, continuous=True)
    with pytest.raises(s.ExecutionUnknown):
        order.first([(cheap, 1023)], listing, 1, 1023, continuous=False)
    with pytest.raises(s.ExecutionUnknown):
        order.first([], listing, 1, 1999, continuous=True)
    assert order.first([], listing, 1, 2000, continuous=True) is None
    for gates in [dict(veto=True), dict(protection=False), dict(affordable=False), dict(reward=False)]:
        with pytest.raises(ValueError):
            order.enter(cheap, listing, 1023, 1, **gates)
    for change in [dict(opening=9500), dict(opening=10300), dict(latency=0), dict(expiry=1023)]:
        with pytest.raises(ValueError):
            replace(order, **change).enter(cheap, listing, 1023, 1)


def test_stop_latches_target_rechecks_and_timer_without_quote():
    arm = s.Protection(9500, 10500, 1200, 10)
    trigger = arm.observe(1000, 9400, mandatory=True)
    assert trigger.reason == "stop"
    assert arm.observe(1200, 11000, prior=trigger) == trigger
    assert arm.executable(trigger, 1009, 9600) is False
    assert arm.executable(trigger, 1010, 9600)
    assert arm.observe(1200, None).reason == "timer"
    assert arm.observe(1200, 10800).reason == "target"
    assert not arm.executable(arm.observe(1200, 10800), 1210, 10400)
    assert s.net_target(10000, 9800, 61, 10, 2) == 10590
    with pytest.raises(ValueError):
        s.net_target(10000, 9800, 61, 10, 2, resistance=10580)


def test_gap_and_causal_correction_leave_unrelated_positions_alone():
    events = (
        replay.Event("missing", 1, 10, "A", "missing"),
        replay.Event("gap", 2, 20, "B", "open", 10200),
        replay.Event("wait", 2, 20, "A", "open", 10500),
        replay.Event("cancel", 2, 20, "C", "cancel"),
    )
    seeded = {"A": 10000, "B": 10400}
    original = replay.proxy(seeded, {"C"}, events)
    assert original["unresolved"] == ["A"] and not original["pending"]
    assert original["gaps"] == {"B": 10200}
    correction = replay.Event("late", 1, 30, "A", "open", 9900, supersedes="missing")
    revised = replay.proxy(seeded, {"C"}, (*events, correction))
    assert revised["gaps"] == {"A": 9900, "B": 10200}
    assert revised == replay.proxy(seeded, {"C"}, reversed((*events, correction)))
    assert original == replay.proxy(seeded, {"C"}, (*events, correction), cutoff=25)


def test_swing_basis_and_training_gap():
    bars = [screen.Bar(i, 10000, 10100, 9900, 10000, 1) for i in range(253)]
    assert screen.levels(bars, 100) == (10000, 9800, 200)
    assert screen.levels(bars, 10, new=2, old=1) == (5020, 4940, 100)
    assert screen.stress(bars, 9800, 100) == 9700
    with pytest.raises(ValueError):
        screen.stress(bars[:-1], 9800, 100)
    with pytest.raises(ValueError):
        screen.levels(bars, 0)
    with pytest.raises(ValueError):
        screen.levels([*bars[:-1], replace(bars[-1], complete=False)], 1)
    h = replay.Holding(10000, 11000, 500, 100).close(10500, 300)
    assert h.stop == 10400
    assert h.close(10700, 700).stop == 10400
    assert h.split(2, 1, 10) == replay.Holding(5200, 5500, 150, 10, 2)


def test_continuation_only_first_cross_volume_and_pullback_window():
    bars = [screen.Bar(i, 100, 101, 99, 100, 100) for i in range(3)]
    cross = screen.Bar(3, 100, 104, 100, 103, 150)
    setup = bars + [cross]
    assert screen.intraday(setup, [100] * 20, 0.01, 0.005) == "continuation"
    assert screen.intraday(setup, [0] * 20, 0.01, 0.005) is None
    assert screen.intraday(setup, [100] * 20, 0.005, 0.01) is None
    revisit = setup + [screen.Bar(4, 103, 105, 101, 104, 100)]
    assert screen.intraday(revisit, [100] * 20, 0.01, 0.005) is None
    assert screen.intraday(revisit, [100] * 20, 0.01, 0.005, pullback=True) == "pullback"


def test_calibration_requires_complete_mature_cell_and_two_sided_evidence():
    sample = {i: [2, 3, -1] for i in range(65)}
    assert s.calibrate(sample, 3, 1, 3) == pytest.approx(4 / 3)
    for invalid in [dict(list(sample.items())[:59]), {**sample, 50: [None]}, {i: [1, -0.5] for i in range(65)}]:
        assert s.calibrate(invalid, 3, 1, 3) is None
    assert screen.band([1, 2, 3, 4, 5, 6], 2) == 0
    assert screen.band([1, 2, 3, 4, 5, 6], Fraction(9, 2)) == 2


@pytest.mark.parametrize("horizon", ["swing", "intraday"])
def test_unfunded_demo(horizon):
    rows = s.demo(horizon)
    assert any(row["score"] is not None for row in rows)
    assert any(row["score"] is None and row["reason"] for row in rows)
    assert all(row["history"][-1] == row["price"] for row in rows)
    for row in rows:
        assert row["spread"] == 5
        assert all(row[k] % 5 == 0 for k in ("price", "stop", "target", "limit"))
        assert all(x % 5 == 0 for x in row["history"])
    json.dumps(rows, allow_nan=False)


def test_all_fixture_bars_use_five_paise_grid():
    for i in range(len(demo.ISSUERS)):
        for bar in [*demo._daily(i), *demo._minutes(i)]:
            assert all(x % 5 == 0 for x in (bar.opening, bar.high, bar.low, bar.close))


def test_ineligible_target_yields_to_timer_without_discarding_hard_protection():
    arm = s.Protection(9500, 10500, 1200, 10)
    target = arm.observe(1000, 10600)
    assert arm.observe(1199, 10000, prior=target) == target
    assert arm.observe(1200, 10600, prior=target) == target
    for bid in (10000, None):
        timer = arm.observe(1200, bid, prior=target)
        assert timer.reason == "timer" and timer.at == 1200
    for trigger in (arm.observe(1000, 9400), arm.observe(1000, 10000, mandatory=True)):
        assert arm.observe(1200, 10000, prior=trigger) == trigger


def test_training_only_consumes_prior_matching_mature_outcomes():
    cell = ("breakout", "NSE", "trail", 10, 0)
    inputs = [m.Fact(str(i), s.Label(cell, i, 100, 120, 100, 200 if i % 4 else -100, 10), 120, 130) for i in range(65)]
    assert s.forecast(inputs, cell, 131, 3, 1, 3) > 0
    assert s.forecast(inputs, cell, 130, 3, 1, 3) is None
    assert s.forecast(inputs, ("breakout", "BSE", "trail", 10, 0), 131, 3, 1, 3) is None
    unresolved = replace(inputs[-1], value=replace(inputs[-1].value, gross=None))
    assert s.forecast([*inputs[:-1], unresolved], cell, 131, 3, 1, 3) is None
    future = replace(inputs[-1], value=replace(inputs[-1].value, matured=140))
    assert s.forecast([*inputs[:-1], future], cell, 131, 3, 1, 3) is None


def test_later_intraday_trade_and_bar_deadline():
    q = m.example(45001)
    assert s.intraday_entry(q, q.listing, 45004, 1, bar_end=0, decision=45000, close=90000, buffer=1000) == q.ask.price
    for candidate, decision in [(replace(q, trade=45000), 45000), (q, 45001)]:
        with pytest.raises(ValueError):
            s.intraday_entry(candidate, q.listing, 45004, 1, bar_end=0, decision=decision, close=90000, buffer=1000)
