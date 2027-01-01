"""Regression checks for the execution-trained offline filters."""

import numpy as np
import pytest

from scripts import execution_learning as ml
from scripts import fx_retest_learning as fx
from scripts import india_signal_quality as india


def test_temporal_partition_and_duplicate_guard():
    rows = [ml.Event("2026-01-02", "X", 1, (5.0,), True, 10)]
    with pytest.raises(ValueError):
        ml.dataset(rows + rows, ("feature",))
    with pytest.raises(ValueError):
        ml.partition(rows, "2026-01-02", "2026-01-02")


def test_india_decision_ignores_future_bars():
    b = np.full((360, 6), 50000, dtype=np.int64)
    b[:, 0] = np.arange(360)
    b[:, 2] += 80
    b[:, 3] -= 70
    a = india.signals("NSE", b)[0]
    b[31:, 1:5] += 300
    assert india.signals("NSE", b)[0] == a
    b[30, 5] = 0
    assert 30 not in [x[0] for x in india.signals("NSE", b)]


def test_retest_delay_and_no_worse_fill():
    t = np.array([0, 120, 250, 370, 500, 600, 660000], dtype=np.int64)
    b = np.array([200, 195, 195, 195, 500, 500, 500], dtype=np.int64)
    a = b + 2
    trade = fx.retest(t, b, a, 0, 1, 190, 196, 200, 250, 660000)
    assert trade == (500, 293)
    b[3] += 1
    assert fx.retest(t, b, b + 2, 0, 1, 190, 196, 200, 250, 660000) == (370, None)


def test_xgb_round_trip_and_period_rejection(tmp_path):
    def rows(day):
        return [
            ml.Event(day, "EURUSD", i, (i % 7, float(i)), True, None if i % 3 == 0 else (95 if i % 7 < 2 else -98))
            for i in range(360)
        ]

    folder = tmp_path / "fx"
    features = ("momentum", "minute")
    a, b, c = map(rows, ["2025-01-03", "2025-02-03", "2025-03-03"])
    with pytest.raises(ValueError):
        ml.fit(folder, "FX", a + b + c, features, "2025-02-01", "2025-03-01")
    manifest = ml.fit(folder, "FX", a + b, features, "2025-02-01", "2025-03-01")
    assert manifest["train_fills"] == 240 and manifest["valid_fills"] == 240
    assert set(manifest["models"]) == {"return", "fill"}
    assert manifest["order_authority"] is False
    with pytest.raises(ValueError):
        ml.predict(folder, "FX", b, features)
    with pytest.raises(ValueError):
        ml.predict(folder, "NSE", c, features)
    with pytest.raises(ValueError):
        ml.predict(folder, "FX", c, features[::-1])
    score, take = ml.predict(folder, "FX", c, features)
    from dataclasses import replace

    changed = [replace(r, net=9999.0, quality=False) for r in c]
    other, veto = ml.predict(folder, "FX", changed, features)
    np.testing.assert_array_equal(score, other)
    assert not veto.any()
    assert np.all(score[take] > 0)
    (folder / "fill.ubj").write_bytes(b"broken")
    with pytest.raises(ValueError):
        ml.predict(folder, "FX", c, features)


def test_fx_book_obeys_attempt_cooldown_and_win_lock():
    def event(i, net):
        return ml.Event("2026-01-02", "GBPUSD", i, (0,), True, net, i * 60000 + 100, i * 60000)

    rows = [event(i, net) for i, net in enumerate([None, 10, -104, 20, 292, 20, 20])]
    attempts, trades = fx.book(rows, [True] * 7)
    assert attempts == 3 and [t["net"] for t in trades] == [-104, 292]
    attempts, trades = fx.book([event(0, 93), event(5, 29)], [True, True])
    assert attempts == len(trades) == 1


def test_fx_sell_and_crossed_tape():
    t = np.array([0, 120, 370, 500, 660000], dtype=np.int64)
    b = np.array([600, 603, 603, 290, 290], dtype=np.int64)
    assert fx.retest(t, b, b + 2, 0, -1, 601, 610, 600, 250, 660000) == (500, 301)
    with pytest.raises(ValueError):
        fx.events("GBPUSD", "2026-01-01", t, b, b - 1)
    with pytest.raises(ValueError):
        fx.retest(t, b, b + 2, 0, -1, 601, 610, 600, 0, 660000)


def test_veto_does_not_admit_replacement():
    from scripts.india_veto_study import veto_only

    b = np.full((360, 6), 30000, dtype=np.int64)
    b[:, 0] = np.arange(360)
    day = "2026-07-01"
    rows = [ml.Event(day, symbol, 30, (0,), ok, -10.0) for symbol, ok in [("AAA", False), ("BBB", True)]]
    tape = {(day, r.symbol): b for r in rows}
    assert india.book("NSE", rows, [False, True], tape)["closed"] == 1
    assert veto_only("NSE", rows, tape) == []
    b[46:, 5] = 0
    with pytest.raises(ValueError, match="Unsettled"):
        veto_only("NSE", rows, tape)


def test_index_and_permission_checks(tmp_path, monkeypatch):
    import json
    import sys

    from scripts import execution_research as cli

    path = tmp_path / "index.json"
    row = dict(day="2026-01-02", symbol="ITC", file="ticks.npz", sha256="bad")
    path.write_text(json.dumps(dict(venue="NSE", unit="ist-minute-paise", sessions=[row])))
    (tmp_path / "ticks.npz").write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="period"):
        cli.sessions(path, "NSE", first="2026-01-03")
    with pytest.raises(ValueError, match="Changed"):
        cli.sessions(path, "NSE")
    with pytest.raises(ValueError, match="venue"):
        cli.sessions(path, "BSE")
    monkeypatch.setattr(
        sys,
        "argv",
        ["cli", "fit", "NSE", str(path), str(tmp_path / "model"), "--validation", "2026-02-01", "--test", "2026-03-01"],
    )
    with pytest.raises(ValueError, match="cleared"):
        cli.main()
    monkeypatch.setattr(
        sys,
        "argv",
        ["cli", "fit", "NSE", str(path), str(tmp_path / "model"), "--validation", "20260201", "--test", "20260301"],
    )
    with pytest.raises(ValueError, match="canonical"):
        cli.main()


def test_stress_reprices_signal_metrics_as_well_as_book(monkeypatch):
    import json
    import tempfile
    from pathlib import Path

    from scripts.execution_validation import compare

    b = np.full((360, 6), 30000, dtype=np.int64)
    b[:, 0] = np.arange(360)
    day = "2026-12-30"
    rows = india.events("NSE", day, "TEST", b)
    monkeypatch.setattr(ml, "predict", lambda *_: (np.ones(len(rows)), np.zeros(len(rows), bool)))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "manifest.json").write_text(json.dumps(dict(p99=0)))

        def run(s):
            return compare(folder, "NSE", rows, india.FEATURES, {(day, "TEST"): b}, s)[0]["books"]["reference"]

        normal, stress = run(2), run(5)
        assert stress["net"] < normal["net"]
        assert stress["mean_fill"] < normal["mean_fill"]
