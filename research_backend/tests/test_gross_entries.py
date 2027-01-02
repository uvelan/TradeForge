"""Offline entry research. Gross and net must reconcile at unchanged execution times."""

import numpy as np
import pytest

from scripts import fx_gross_study as fx
from scripts import fx_retest_learning as engine
from scripts import india_gross_study as india


def test_long_midpoint_spread_and_adverse_execution():
    check_side(1)


def test_short_midpoint_spread_and_adverse_execution():
    check_side(-1)


def check_side(side):
    t = np.array([0, 120, 370, 500, 660000])
    b = np.array([600, 600 - 5 * side, 600 - 5 * side, 600 + 320 * side, 600])
    a = b + np.array([2, 2, 2, 3, 2])
    bounds = (590, 596) if side == 1 else (604, 610)
    args = (t, b, a, 0, side, *bounds, 600, 250, 660000)
    seen = []
    result = engine.retest(*args, strict_cost=True, on_fill=lambda i, j: seen.append((i, j)))
    assert result == engine.retest(*args, strict_cost=True)
    assert seen == [(2, 3)]
    x = fx.attribution(b, a, side, 2, 3)
    assert x["gross"] == 325 + 0.5 * side and x["spread"] == 2.5
    assert result == (500, x["gross"] - x["spread"] - x["slip"] - x["fees"])


def test_cancel_does_not_report_a_trade():
    t = np.array([0, 120, 370, 500, 660000])
    b = np.array([600, 595, 590, 920, 600])
    a = b + np.array([2, 2, 6, 2, 2])
    assert engine.retest(
        t, b, a, 0, 1, 590, 596, 600, 250, 660000, strict_cost=True, on_fill=lambda *args: pytest.fail("cancelled")
    ) == (370, None)
    with pytest.raises(ValueError):
        fx.attribution(b, a, 1, 2, 2)
    with pytest.raises(ValueError):
        fx.replay("EURUSD", "2024-05-10", (t, b, a), 250.0)


def test_fx_selection_cannot_bypass_quality():
    values = dict(atr=5, move5=4, move15=1, move30=10, gap=4, impulse=1, tick_ratio=2)

    def row():
        return tuple(values.get(k, 0) for k in engine.FEATURES)

    assert fx.choices(row(), False) == ()
    assert fx.choices(row(), True) == ("screen", "resume")
    values.update(move15=7)
    assert fx.choices(row(), True) == ("screen", "expansion")
    values.update(tick_ratio=1)
    assert fx.choices(row(), True) == ("screen",)


def tape():
    b = np.tile([0, 30000, 30010, 29990, 30000, 1000], (360, 1)).astype(np.int64)
    b[:, 0] = np.arange(360)
    return b


def snapshot():
    group = {s: tape() for s in "ABCDEF"}
    b = group["A"]
    b[29, 1:5] = [30000, 30000, 29600, 29600]
    b[30, 1:] = [29600, 29700, 29500, 29700, 2000]
    return group


def test_leave_one_out_recovery_needs_five_peers_and_no_future():
    group = snapshot()
    assert india.select("NSE", group) == {"recovery": (30, "A")}
    for b in group.values():
        b[31:, 5] = 0
    assert india.select("NSE", dict(reversed(group.items()))) == {"recovery": (30, "A")}
    group["F"][28, 5] = 0
    assert not india.select("NSE", group)


def test_strength_and_tie_break():
    group = snapshot()
    for s in "BA":
        b = group[s]
        b[25, 1:5] = [30500] * 4
        b[29, 1:5] = [30200] * 4
        b[30, 1:] = [30200, 30300, 30200, 30300, 2000]
    assert india.select("BSE", group)["leader"] == (30, "A")


def test_one_share_accounting_and_missing_instruments():
    group = snapshot()
    d = "2024-08-01"
    group["A"][46, 1:5] = [30100] * 4
    data = {(d, n): b for n, b in group.items()}
    r = india.compare("NSE", [d], data, d, symbols="ABCDEFG")
    assert r["missing_test"] == 1 and r["priced_test"] == 6
    for s in ("2", "5"):
        book = r["books"][s]["recovery"]
        (trade,) = book["trades"]
        assert trade["gross"] == 100 and trade["commitment"] <= 100000
        assert book["net"] == 100 - book["slip"] - book["fees"]
        assert trade["exit"] == 46 and trade["minute"] == 30
    group["A"][46:, 5] = 0
    r = india.compare("NSE", [d], data, d, symbols=group)
    assert r["books"]["2"]["recovery"]["unresolved"]


def test_observed_quiet_month_is_distinct_from_missing(monkeypatch, tmp_path):
    day = "2024-01-02"
    start = int(np.datetime64(day, "ms").astype(np.int64))
    t = start + np.arange(1440, dtype=np.int64) * 60000
    b = np.full_like(t, 100000)
    receipts = {f"Exness_{s}_Raw_Spread_2024_01.zip": "test" for s in engine.PAIRS}
    monkeypatch.setattr(fx, "sessions", lambda *args: [(day, (t, b, b + 2))])
    r = fx.month(tmp_path, "2024-01", receipts)
    assert r["events"] == 0 and set(r["coverage"].values()) == {"empty"}
    assert r["books"]["250"]["resume"]["trades"] == []
    monkeypatch.setattr(fx, "sessions", lambda *args: [(day, None)])
    with pytest.raises(ValueError, match="coverage"):
        fx.month(tmp_path, "2024-01", receipts)


def test_sparse_peers_are_not_evidence_of_no_signal():
    group = snapshot()
    d = "2024-08-01"
    group["F"][28, 5] = 0
    data = {(d, n): b for n, b in group.items()}
    r = india.compare("BSE", [d], data, d, symbols=group)
    assert r["priced_test"] == 6
    assert r["peer_slots"] == {d: 0} and not r["peer_coverage"]
    group["F"][28, 5] = 1000
    r = india.compare("BSE", [d], data, d, symbols=group)
    assert r["peer_slots"] == {d: 63} and r["peer_coverage"]


def test_paired_days_use_ratio_of_sums_and_group_simultaneous_exits():
    from scripts.gross_comparison import paired

    days = ["2024-01-01", "2024-01-02", "2024-01-03"]

    def deal(day, name, amount):
        return dict(day=days[day], symbol=name, minute=30, exit=46, net=amount - 2, gross=amount, fees=1, slip=1)

    rows = [deal(1, "C", 4), deal(0, "B", 10), deal(0, "A", -8)]
    r = paired(days, rows, [deal(0, "A", -8)])
    assert r["gross_per_fill"] == 2 and r["gross_per_fill_change"] == 10
    assert r["drawdown"] == 2 and r["active_days"] == 2
    assert 0 < r["omitted"] < 10000
    empty = paired(days, [], rows)
    assert empty["omitted"] == 10000 and empty["delta_per_fill_ci"] is None
    for bad in [
        rows + rows,
        [dict(rows[0], fees=-1)],
        [dict(rows[0], gross=np.nan)],
        [dict(rows[0], day="2023-01-01")],
    ]:
        with pytest.raises(ValueError):
            paired(days, bad, rows)
