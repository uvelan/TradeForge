from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from scripts.india_v4 import (
    Window, capped_quantity, crossing_masks, distance_mask, exit_reason, lagged_lists, long_bias, long_terms, watchlist,
)


def sample():
    dates = pd.date_range("2022-01-01", periods=22).strftime("%Y-%m-%d")
    keys = [f"NSE_EQ|INE{i:09d}" for i in range(7)]
    cash = pd.DataFrame([(day, key, 200, 203, 1_000_000_000)
                         for day in dates for key in reversed(keys)],
                        columns=["date", "key", "low", "high", "turnover_inr"])
    return dates, keys, cash


def test_rank_is_lagged_and_missing_history_does_not_get_compressed():
    ds, keys, cash = sample()
    cash = cash[~((cash.date == ds[4]) & (cash.key == keys[0]))].copy()
    cash.loc[(cash.date >= ds[20]) & (cash.key == keys[6]), "turnover_inr"] *= 3
    ranked = lagged_lists(cash, ds)
    assert not ranked[ds[19]]
    assert watchlist(ranked[ds[20]]) == tuple(keys[1:6])
    assert ranked[ds[21]][0] == keys[6]
    assert keys[0] not in ranked[ds[21]]
    assert not watchlist(keys[:2])


def test_adr_and_value_limits():
    ds, keys, cash = sample()
    for i, high in enumerate([202, 203, 209, 210]):
        cash.loc[cash.key == keys[i], "high"] = high
    cash.loc[cash.key == keys[4], "turnover_inr"] -= 1
    assert lagged_lists(cash, ds)[ds[20]] == (keys[1], keys[2], keys[5], keys[6])


def test_reject_duplicate_or_bad_identity():
    ds, _, cash = sample()
    with pytest.raises(ValueError):
        lagged_lists(pd.concat([cash, cash.iloc[:1]]), ds)
    with pytest.raises(ValueError):
        lagged_lists(cash, ds[::-1])
    with pytest.raises(ValueError):
        lagged_lists(cash.assign(key="BSE_EQ|INE001A01036"), ds)
    with pytest.raises(ValueError):
        lagged_lists(cash.replace({"key": {cash.key.iloc[0]: "NSE_EQ|INE001A0103X"}}), ds)


def test_fresh_crossing_and_rvol():
    volume = np.full((21, 75), 100.)
    volume[-1] = 150
    close = np.full(75, 100.)
    close[7:9] = 101  # 09:55 cannot be carried over into the window.
    close[[10, 12, 14, 26, 50, 60, 61]] = 101
    volume[-1, 12] = 149
    volume[0, 14] = np.nan
    hit, gap = crossing_masks(100, volume, close)
    assert np.flatnonzero(hit).tolist() == [10, 50, 60]
    assert np.flatnonzero(gap).tolist() == [14]
    volume[:, 11:] = np.nan
    close[11:] = 102
    assert crossing_masks(100, volume, close)[0][10]
    with pytest.raises(ValueError):
        crossing_masks(100, volume[1:], close)


def test_complete_pairs_and_exclusive_deadlines():
    for minute in [595, 600, 685, 690, 805, 810, 860, 865]:
        j = (minute - 555) // 5 - 1
        v = np.ones((21, 75))
        v[-1, j] = 2
        c = np.ones(75)
        c[j] = 2
        assert bool(crossing_masks(1, v, c)[0][j]) == (minute in (600, 685, 810, 860))
        v[-1, j - 1] = 0
        assert not crossing_masks(1, v, c)[0].any()
        assert not crossing_masks(np.nan, v, c)[0].any()


def test_stop_sensitivity_uses_next_open_only():
    op = np.full(75, 500.)
    op[10] = 499.99
    op[12] = np.nan
    mask = distance_mask(499, 495, op)
    assert not mask[9] and mask[10] and not mask[11] and not mask[-1]


def test_window_lifetime_and_buffer():
    window = Window(920, 930, 2)
    assert window.expiry(600) == 630
    assert window.expiry(675) == 690
    assert window.expiry(690) is None
    assert window.expiry(860) == 863
    assert window.expiry(865) is None
    assert Window(905, 930, 2).expiry(860) is None
    with pytest.raises(ValueError):
        Window(920, 930, 0)


def test_bias_needs_nifty_volume_and_sector():
    inputs = dict(prior_high=106, prior_low=100, earlier_high=104, earlier_low=99,
                  prior_close=105, ema20=102, at_0930=106, vwap=104, sector_rank=2)
    assert long_bias(**inputs)
    for change in [dict(vwap=None), dict(sector_rank=3), dict(at_0930=101), dict(ema20=np.nan)]:
        assert not long_bias(**(inputs | change))


def test_cost_inclusive_risk_and_room():
    def terms(stop="496", obstacle="510.25", budget="2500", cost=".75"):
        return long_terms(*map(Decimal, ["500", stop, cost, obstacle, budget]))
    assert terms() == (526, Decimal("510.25"))
    assert terms(stop="497")
    assert terms(stop="497.01") is None
    assert terms(obstacle="510.24") is None
    assert terms(budget="4.74") is None
    assert terms(cost="NaN") is None


def test_incubation_gap_and_sector_caps():
    inputs = dict(equity=Decimal(500000), free_cash=Decimal(500000), budget=Decimal(2500),
                  open_risk=Decimal(0), sector_risk=Decimal(0))
    def size(**changes):
        return capped_quantity(*map(Decimal, ("500", "496", ".75", "511")), **(inputs | changes))
    assert size() == 263
    assert size(overnight=True) == 100
    assert size(overnight=True, through_results=True) == 33
    assert size(open_risk=Decimal(7500), sector_risk=Decimal(7500)) == 0
    assert size(open_risk=Decimal(20000)) == 0
    assert size(free_cash=Decimal(500)) == 0
    assert size(budget=Decimal(0)) == 0


def test_exit_priority_and_unknowns():
    args = dict(stopped=False, forced=False, time_check=True)
    assert exit_reason(net_r=.49, **args) == "TIME"
    assert exit_reason(net_r=.5, **args) is None
    assert exit_reason(net_r=2, **args) == "TARGET"
    assert exit_reason(net_r=None, **args) == "UNPRICED"
    assert exit_reason(net_r=2, stopped=True, forced=True, time_check=True) == "STOP"
