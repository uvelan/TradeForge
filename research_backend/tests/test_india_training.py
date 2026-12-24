"""Offline checks for Upstox research data integrity and chronology."""
from collections import Counter
from datetime import date
import gzip

import numpy as np
import pytest

from scripts import india_features as features, india_train as trainer, india_upstox as provider


def bars():
    m = np.arange(360, dtype=np.int64)
    price = m + 10000
    return np.column_stack([m, price, price+10, price-10, price+5, m+1])


def test_lookahead_and_entry():
    data = bars()
    x, gross, idx = features.examples(data)
    assert (idx[0], idx[-1]) == (30, 340)
    assert gross[0] == pytest.approx(10000 * (data[45, 4]/data[31, 1]-1))
    assert x[0, 4] == pytest.approx(31 / data[10:30, 5].mean())
    data[31:, 1:5] += 500
    data[45, 5] = 0
    xx, gg, ii = features.examples(data)
    assert ii[0] == 30 and np.isnan(gg[0])
    np.testing.assert_array_equal(x[0], xx[0])
    assert 45 not in ii and 65 not in ii and 70 in ii


def test_flat_price_and_missing():
    data = bars()
    data[:, 1:5] = 12345
    data[10] = 0
    x, _, idx = features.examples(data)
    assert idx[0] == 35
    assert (x[:, 5] == .5).all()
    with pytest.raises(ValueError):
        features.examples(data[:359])


def test_split_whole_days():
    day = np.repeat(np.arange(100), 3)[::-1]
    train, val, test = features.split_days(day)
    assert [int(k.sum()) for k in (train, val, test)] == [210, 45, 45]
    assert day[train].max() < day[val].min() <= day[val].max() < day[test].min()
    with pytest.raises(ValueError):
        features.split_days(day[:25])


def test_selection_no_overlap():
    keep = features.selections(np.array([.8,.9,.8,.7,.75,.6]), np.array([1,1,1,1,2,2]),
                               np.array(list("AAABAA")), np.array([45,40,30,30,30,50]), .7)
    assert keep.tolist() == [True, False, True, True, True, False]


def test_candle_grid_and_excluded_close(monkeypatch):
    d = "2026-12-23"
    def candle(t):
        return [f"{d}T{t}:00+05:30", 103.25, 104, 103, 104, 200, 0]
    counts = Counter()
    packet = dict(data=dict(candles=[candle("15:39"), candle("15:15"), candle("09:15")], start=d, end=d))
    monkeypatch.setattr(trainer.calendar, "segments", lambda *_: [[0, 10**14]])
    [(day, values)] = trainer.regular_sessions(packet, "NSE", counts, {})
    assert str(day) == d and counts["observed"] == 1 and counts["outside_window"] == 2
    assert values[0, 1] == 10325 and values[1, 5] == 0
    packet["data"]["candles"].append(candle("09:15"))
    with pytest.raises(ValueError, match="Duplicate"):
        list(trainer.regular_sessions(packet, "NSE", Counter(), {}))


def test_page_identity_and_checksum(tmp_path):
    a, b = date(2026, 1, 30), date(2026, 2, 3)
    pages = list(provider.month_pages(a,b))
    assert pages == [(a, date(2026, 1, 31)), (date(2026, 2, 1), b)]
    path, asset, left, right = next(provider.pages(tmp_path, "BSE", a,b))
    path.parent.mkdir()
    data = dict(key=asset.key, symbol=asset.symbol, start=str(left), end=str(right), candles=[])
    packet = dict(data=data, digest=provider.hashlib.sha256(provider.encode(data)).hexdigest())
    path.write_bytes(gzip.compress(provider.encode(packet)))
    assert provider.read_page(path, asset, left, right) == packet
    with pytest.raises(ValueError):
        provider.read_page(path, asset, left, b)
    data["symbol"] = "OTHER"
    path.write_bytes(gzip.compress(provider.encode(packet)))
    with pytest.raises(ValueError):
        provider.read_page(path, asset, left, right)
