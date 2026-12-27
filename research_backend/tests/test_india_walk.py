"""Research-only chronology, missing data and selection checks."""
from collections import Counter
import json

import numpy as np
import pytest

from scripts import india_indices as indices, india_train, india_validation as validation
from scripts.india_context import CONTEXT, context_features
from scripts.india_walk import score, metrics, load_data


def day_block():
    m = np.arange(360, dtype=np.int64)
    p = 10000 + m
    return np.column_stack([m, p, p+3, p-3, p, m+1]), p.astype(float)+100, p.astype(float)+300


def test_no_future_changes_and_vwap_values():
    bars, sector, broad = day_block()
    x = context_features(bars, [30], sector, broad)[0]
    assert len(x) == len(CONTEXT) == 8
    expected = np.average(bars[:31, 4], weights=bars[:31, 5])
    assert x[0] == pytest.approx(bars[30, 4]/expected - 1)
    assert x[2] == pytest.approx(np.log(sector[30]/sector[15]))
    assert x[4] == pytest.approx(x[2] - np.log(broad[30]/broad[15]))
    assert x[5] == pytest.approx(np.log(broad[30]/broad[0]))
    assert x[7] > 0
    bars[31:, 1:] *= 5
    sector[31:] = broad[31:] = np.nan
    np.testing.assert_array_equal(x, context_features(bars, [30], sector, broad)[0])


def test_missing_quotes_do_not_carry_forward():
    bars, sector, broad = day_block()
    sector[30] = np.nan
    broad[25] = np.nan
    first, later = context_features(bars, [30, 90], sector, broad)
    assert np.isnan(first[[2, 3, 4, 6, 7]]).all()
    assert np.isfinite(later).all()
    assert np.isnan(context_features(bars, [30], sector, np.ones(360))[0, 7])
    with pytest.raises(ValueError):
        context_features(bars, [29], sector, broad)


def test_quarantine_opening_bar_only():
    row = ["2024-06-25T09:15:00+05:30", 105, 104, 99, 100, 20]
    data = {"data": dict(start="2024-06-25", end="2024-06-25", symbol="TEST", candles=[row])}
    disputed = []
    with pytest.raises(ValueError):
        list(india_train.regular_sessions(data, "BSE", Counter(), {}))
    assert not list(india_train.regular_sessions(data, "BSE", Counter(), {}, quarantine=disputed))
    assert disputed[0]["symbol"] == "TEST"
    row[1], row[5] = 103, -100
    assert not list(india_train.regular_sessions(data, "BSE", Counter(), {}, quarantine=disputed))
    assert disputed[-1]["reason"] == "NEGATIVE_OPEN_VOLUME"
    row[1], row[5] = 105, 20
    row[0] = "2024-06-25T09:16:00+05:30"
    with pytest.raises(ValueError):
        list(india_train.regular_sessions(data, "BSE", Counter(), {}, quarantine=disputed))


def test_folds_chronological_only_and_no_double_scoring():
    days = np.repeat(np.arange("2022-01-01","2026-12-24",dtype="datetime64[D]").astype(str), 2)[::-1]
    seen = np.zeros(len(days))
    for name, fit, valid, test in validation.folds(days):
        assert max(days[fit]) < min(days[valid]) <= max(days[valid]) < min(days[test])
        assert min(days[test]) == name
        seen[test] += 1
    np.testing.assert_array_equal(seen, days >= "2023-01-01")
    with pytest.raises(ValueError):
        list(validation.folds(days[days >= "2023-01-01"]))


def test_validation_rejects_future_missing_sparse_and_inconsistent():
    rec = dict(config_id="a", split="validation", fold="2023", priced=300, unpriced=1, mean_net_bps=2)
    assert validation.select_config([rec], ["2023"]) == "a"
    for invalid in ([rec, rec], [dict(rec, fold="2024")], [dict(rec, split="test")],
                    [dict(rec, priced=99)], [dict(rec, unpriced=15)], [dict(rec, mean_net_bps=np.nan)]):
        with pytest.raises(ValueError):
            validation.select_config(invalid, ["2023"])
    with pytest.raises(ValueError):
        validation.select_config([rec], ["2023","2024"])
    assert validation.select_config([rec,dict(rec,config_id="b",mean_net_bps=5)],["2023"])=="b"


@pytest.mark.parametrize("priced,unknown,eligible", [
    (0, 0, False), (99, 0, False), (100, 0, True), (194, 6, False), (195, 5, True),
])
def test_coverage_is_separate_from_profitability(priced, unknown, eligible):
    records = [dict(config_id=name, split="validation", fold="2023", priced=priced,
                    unpriced=unknown, mean_net_bps=value) for name, value in (("a", -2.), ("b", -1.))]
    if eligible:
        # The historical control ranks even a losing grid. This is never approval.
        assert validation.select_config(records, ["2023"]) == "b"
    else:
        with pytest.raises(ValueError, match="coverage"):
            validation.select_config(records, ["2023"])


def test_missing_earlier_block_cannot_be_borrowed_from_another_configuration():
    row = dict(config_id="a", split="validation", fold="2023", priced=100, unpriced=0, mean_net_bps=1.)
    with pytest.raises(ValueError, match="coverage"):
        validation.select_config([row, dict(row, config_id="b", fold="2024")], ["2023", "2024"])


def test_missing_priced_listing_stops_before_training(monkeypatch, tmp_path):
    from scripts import india_walk

    days = np.arange("2022-01-01", "2026-12-24", dtype="datetime64[D]").astype(str)
    symbols = np.resize(list(india_walk.LISTINGS), len(days))
    net = np.zeros(len(days))
    net[(symbols == symbols[0]) & (days >= "2022-10-03") & (days < "2023-01-01")] = np.nan
    data = (None, net, days, symbols, None)
    monkeypatch.setattr(india_walk, "load_data", lambda *_: (data, []))
    monkeypatch.setattr(india_walk, "train", lambda *_: pytest.fail("unexpected fit"))
    with pytest.raises(ValueError, match="Insufficient priced listings"):
        india_walk.run(tmp_path, tmp_path/"out", "NSE")


def test_negative_return_scores_cooldown_and_unpriced():
    selected = score(np.array([-2., -1., -3.]), -2., np.ones(3), np.ones(3), np.array([30,35,50]))
    assert selected.tolist() == [True,False,False]
    assert metrics(np.array([np.nan,15.,1.]), selected) == dict(
        priced=0, unpriced=1, mean_net_bps=None, win_rate=None)


def test_missing_metadata_and_sector_map(tmp_path):
    assert set(indices.MAPPING) == set(indices.source.LISTINGS)
    assert indices.MAPPING["INFY"] == "Nifty IT" and indices.MAPPING["SBIN"] == "Nifty Bank"
    (tmp_path/"BSE-2022.json").write_text(json.dumps({"venue":"NSE"}))
    with pytest.raises(ValueError, match="Unverified"):
        load_data(tmp_path, "BSE")
