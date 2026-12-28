from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from scripts import playbook_setups as rules


def grid():
    return np.tile([100., 101., 99., 100., 100.], (75, 1))


def test_vwap_first_break_and_missing_history():
    v = np.full((20, 75), 100.)
    bars = grid()
    bars[6] = [100, 103, 100, 102, 100]
    bars[7] = [100, 104, 99, 103, 50]
    bars[8] = [102, 103, 101, 102, 100]
    bars[9] = [102, 105, 101, 104, 150]
    bars[10] = [104, 106, 103, 105, 160]
    assert np.flatnonzero(rules.intraday(bars, v)[0]).tolist() == [9]
    bars[9, 4] = 149
    assert not rules.intraday(bars, v)[0].any()
    bars[9, 4] = 150
    v[1, 9] = np.nan
    assert not rules.intraday(bars, v)[0].any()
    bars[1] = np.nan
    ready = rules.intraday(bars, np.full_like(v, 100))[2]
    assert ready[0] and not ready[1:].any()


def test_ordered_sweep_gap_and_retest():
    b = grid()
    b[12, 1] = 102
    b[15] = [99, 100, 97, 100, 150]
    b[16] = [100, 107, 100, 106, 200]
    b[17] = [106, 108, 104, 107, 200]
    b[18] = [106, 107, 101, 104, 150]
    assert rules.gap_retests(b[:18], [15]) == []
    assert rules.gap_retests(b, [15]) == [18]
    assert np.flatnonzero(rules.intraday(b, np.full((20, 75), 100.))[1]).tolist() == [18]
    b[17, 2] = 99
    assert not rules.gap_retests(b, [15])
    b[17, 2] = 104
    b[18:24, :4] = [106, 108, 104, 107]
    b[24, :4] = [106, 107, 101, 104]
    assert not rules.gap_retests(b, [15])


def test_late_reclaim_requires_a_fresh_sweep():
    b = grid()[:6]
    b[:3] = [99, 100, 97, 98, 150]
    b[3] = [98, 101, 97, 100, 150]
    b[5] = [100, 101, 97, 100, 150]
    assert rules.sweep_reclaims(b, 99, 0) == [5]


def test_no_partial_week_or_early_confirmation():
    dates = pd.bdate_range("2025-01-06", periods=10)
    frame = pd.DataFrame(grid()[:10], columns=["open","high","low","close","shares"], index=dates)
    frame.loc[dates[6], "low"] = 98
    assert rules.weekly_reclaims(frame, dates) == [dates[-1]]
    assert rules.weekly_reclaims(frame.iloc[:-1], dates) == []
    frame.loc[dates[0], "high"] = np.nan
    assert rules.weekly_reclaims(frame, dates) == []


def test_pead_needs_available_disclosure_and_completed_flag():
    x = np.arange(210, dtype=float) + 100
    f = pd.DataFrame(dict(open=x, high=x+1, low=x-1, close=x, shares=100))
    f.iloc[205:] = [[310, 316, 310, 314, 150], [314, 315, 311, 313, 90],
                    [313, 315, 311, 312, 75], [312, 314, 311, 313, 70], [313, 318, 313, 317, 200]]
    assert not rules.swing(f).PEAD.any()
    assert not rules.swing(f, results={205:210}).PEAD.any()
    assert rules.swing(f, results={205:205}).PEAD.tolist().count(True) == 1
    with pytest.raises(ValueError):
        rules.swing(f.iloc[::-1])


def test_btst_needs_both_volume_and_open_interest():
    assert rules.btst(910, 100, 100, 90, 120, 100, 12, 11)
    assert not rules.btst(925, 100, 100, 90, 120, 100, 12, 11)
    assert not rules.btst(920, 100, 100, 90, 120, 100, None, 11)
    assert not rules.btst(920, 100, 100, 90, 120, 100, 11, 11)


def test_btst_uses_continuous_market_only():
    fields = (100, 100, 90, 120, 100, 12, 11)
    assert rules.btst(924, *fields, session=date(2026, 7, 31))
    assert not rules.btst(925, *fields, session=date(2026, 7, 31))
    assert rules.btst(914, *fields, session=date(2026, 8, 3))
    assert not rules.btst(915, *fields, session=date(2026, 8, 3))
    assert not rules.btst(915, *fields)
    assert not rules.btst(910, *fields, session=date(2025, 10, 21))
    assert not rules.btst(910, *fields, session=date(2026, 1, 15))
    assert rules.btst(910, *fields, session=date(2026, 2, 1))


def test_currency_clocks_releases_lots_and_expiry():
    t = datetime(2025, 3, 17, 7, tzinfo=timezone.utc)
    inputs = dict(spread=1, distance=10, loss_per_lot=200, budget=500, tradable_until=t+timedelta(days=1))
    assert rules.currency_lots(t, [], **inputs) == 2
    assert rules.currency_lots(t, None, **inputs) == 0
    assert rules.currency_lots(t, [t+timedelta(minutes=30)], **inputs) == 0
    for change in [dict(budget=199), dict(spread=1.01), dict(tradable_until=t), dict(tradable_until=None)]:
        assert not rules.currency_lots(t, [], **(inputs | change))
    assert not rules.currency_lots(t-timedelta(hours=1), [], **inputs)
    summer = datetime(2025, 6, 23, 6, tzinfo=timezone.utc)
    assert rules.currency_lots(summer, [], **(inputs | dict(tradable_until=summer+timedelta(days=1)))) == 2


def test_currency_requires_complete_range_and_target_beyond_retest():
    t = datetime(2025, 3, 17, 1, 5, tzinfo=timezone.utc)
    times = [t+timedelta(minutes=5*i) for i in range(80)]
    bars = np.tile(grid()[0], (80, 1))
    bars[72:76] = [[99, 100, 97, 100, 150], [100, 107, 100, 106, 200],
                   [106, 108, 104, 107, 200], [106, 107, 101, 104, 150]]
    with pytest.raises(ValueError):
        rules.currency_sweeps(bars[1:], times[1:])
    assert not rules.currency_sweeps(bars, times)
    bars[0, 1] = 110
    assert rules.currency_sweeps(bars, times) == [(75, "BUY", 110)]
    bars[:, :4] = 200 - bars[:, [0, 2, 1, 3]]
    assert rules.currency_sweeps(bars, times) == [(75, "SELL", 90)]
