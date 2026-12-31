"""Only synthetic candles, no provider access."""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import india_cost_history as archive
from scripts import india_cost_study as sim
from scripts.india_cost_history import verified_design

DAY = date(2025, 1, 2)


def tape(price=30000):
    bars = np.tile(np.array([0, price, price + 5, price - 5, price, 1], dtype=np.int64), (360, 1))
    bars[:, 0] = np.arange(360)
    return bars


def replay(session, *, venue="NSE"):
    return sim.study(venue, [(DAY, session)])["results"]


@pytest.mark.parametrize("v", ["NSE", "BSE"])
def test_one_share_costs_prefix_and_stress(v):
    bars = tape()
    bars[31, 3] = 1
    bars[46, 1:5] += 500
    result = replay({"ITC": (bars, {30: True})}, venue=v)
    timer = result["timer_0"]
    assert timer["closed"] == timer["wins"] == 1
    assert timer["gross"] == 500
    assert timer["fees"] == sim.cost(v, 30000, 30500)
    assert timer["net"] == timer["gross"] - timer["fees"]
    assert result["cost_0"]["blocked"] == {"COST_FILTER": 1}
    assert result["stop20_0"]["trades"] == timer["trades"]
    assert result["timer_2"]["net"] < timer["net"]
    assert result["timer_5"]["net"] < result["timer_2"]["net"]
    bars[30, 2] += 500
    assert replay({"ITC": (bars, {30: True})}, venue=v)["cost_0"]["closed"] == 1


@pytest.mark.parametrize(("opening", "sell"), [(30000, 29940), (29800, 29800)])
def test_stop_gap_and_cooldown(opening, sell):
    bars = tape()
    bars[35, 1] = opening
    bars[35, 3] = 29750
    result = replay({"ITC": (bars, {30: True, 35: True})})
    stop = result["stop20_0"]
    assert stop["trades"][0]["sell"] == sell
    assert stop["blocked"] == {"REPEAT": 1}
    assert stop["matched"]["common"] == 1
    assert stop["matched"]["delta"] == stop["net"] - result["timer_0"]["net"]
    assert result["timer_0"]["blocked"] == {"HELD_OR_COOLDOWN": 1}


def test_selection_order_and_attribution():
    # Input dictionary order must not change listing priority.
    result = replay({"ITC": (tape(), {30: True}), "HDFCBANK": (tape(), {30: True})})
    assert result["timer_0"]["listings"]["HDFCBANK"]["closed"] == 1
    change = result["without_hdfc_0"]["matched"]
    assert change["common"] == 0 and change["added"]["closed"] == change["omitted"]["closed"] == 1


def test_coverage_and_causality():
    bars = tape()
    bars[5, 5] = 0
    report = sim.study("BSE", [(DAY, {"ITC": (bars, {30: True, 35: False})})])
    assert sum(sum(x.values()) for x in report["coverage"].values()) == 630
    assert report["coverage"]["ITC"]["scored"] == 2
    assert report["results"]["liquid30_0"]["blocked"] == {"THIN_HISTORY": 1}
    assert not report["order_authority"] and not report["promoted"]
    bars[28, 5] = 0
    with pytest.raises(ValueError, match="continuous history"):
        replay({"ITC": (bars, {30: True})})


def test_missing_price_and_unsettled_exit_block_future_admissions():
    bars = tape()
    bars[31, 5] = 0
    assert replay({"ITC": (bars, {30: True})})["timer_0"]["blocked"] == {"NO_PRINT": 1}
    bars = tape()
    bars[46:, 5] = 0
    result = sim.study("NSE", [(DAY, {"ITC": (bars, {30: True})}),
                               (DAY + timedelta(days=1), {"ITC": (tape(), {30: True})})])
    row = result["results"]["timer_0"]
    assert row["unresolved"]["buy"] == 30000 and row["closed"] == 0
    assert row["blocked"] == {"UNRESOLVED": 1}


def test_fee_reserve_cumulative_losses_and_no_reinvestment():
    assert sim.CAP_PAISE == 100000
    assert replay({"ITC": (tape(99999), {30: True})})["timer_0"]["blocked"] == {"CAP": 1}
    bars = tape()
    bars[46, 1:5] -= 10000
    rows = [(DAY, {"ITC": (bars, {30: True})}),
            (DAY + timedelta(days=1), {"ITC": (tape(91000), {30: True})})]
    row = sim.study("NSE", rows)["results"]["timer_0"]
    assert row["losses"] == -row["net"] and row["peak"] <= 100000
    assert row["closed"] == 1 and row["blocked"] == {"CAP": 1}
    bars[46, 1:5] += 20000
    rows[1][1]["ITC"] = tape(100000), {30: True}
    assert sim.study("NSE", rows)["results"]["timer_0"]["blocked"] == {"CAP": 1}


def test_session_limits():
    symbols = ("ITC", "LT", "SBIN", "TCS")
    session = {s: (tape(), {30+j*20: True}) for j, s in enumerate(symbols)}
    assert replay(session)["timer_0"]["blocked"] == {"ATTEMPTS": 1}
    session["ITC"][0][46, 1:5] += 500
    assert replay(session)["timer_0"]["blocked"] == {"WIN_LOCK": 3}
    with pytest.raises(ValueError, match="repeated"):
        sim.study("NSE", [(DAY, session), (DAY, session)])


def test_reject_corrupt_data_and_unmatched_design():
    bars = tape()
    with pytest.raises(ValueError, match="coverage"):
        verified_design(bars, np.ones(360), np.arange(1, 361), {}, None)
    for col, value in [(0, 12), (2, 5), (5, -1)]:
        bars = tape()
        bars[30, col] = value
        with pytest.raises(ValueError):
            replay({"ITC": (bars, {30: True})})
    with pytest.raises(ValueError):
        replay({"ITC": (tape(), {30: 1})})
    with pytest.raises(ValueError):
        sim.study("FX", [])


def test_unresolved_comparison_never_implies_added_trade():
    bars = tape()
    bars[32, 3] -= 500
    bars[46:, 5] = 0
    result = replay({"ITC": (bars, {30: True})})
    assert not result["timer_0"]["complete"] and result["stop20_0"]["complete"]
    assert result["stop20_0"]["matched"] is None


def test_reproduce_fold_and_reject_mixed_records(tmp_path, monkeypatch):
    days = np.array(["2022-01-03", "2022-12-01", "2023-01-02"])
    fold = "2023-01-01"
    masks = tuple(np.arange(3) == i for i in range(3))
    monkeypatch.setattr(archive, "folds", lambda _: [(fold, *masks)])
    features = list(archive.india_walk.ALL)
    model = SimpleNamespace(feature_name=lambda: features, current_iteration=lambda: 1,
                            predict=lambda x, num_threads: x[:, 0])
    monkeypatch.setattr(archive.boosting, "load", lambda *a, **k: model)
    trials = [dict(config_id=f"{m[0]}-{q}", fold=fold, split="validation", priced=100, unpriced=0,
                   mean_net_bps=1.0, threshold=0.5, rounds=1)
              for m in archive.india_walk.MODELS[1:] for q in archive.india_walk.QUANTILES]
    audit = dict(fold=fold, train_end=days[0], valid_start=days[1], valid_end=days[1], test_start=days[2],
                 test_end=days[2], samples=1, config_id=archive.select_config(trials, [fold]),
                 model_sha256="mock", candidate=dict(threshold=0.5, rounds=1))
    report = dict(venue="NSE", provider="UPSTOX", diagnostic_only=True, order_authority=False, promoted=False,
                  features=features, source_sha256=["dataset"], folds=[], final_audit=audit, trials=trials)
    data = (np.full((3, len(features)), 0.5), np.full(3, np.nan), days, np.array(["ITC"]*3), np.array([30]*3))

    def run(score=0.5):
        (tmp_path / "report.json").write_text(json.dumps(report))
        np.savez(tmp_path / "predictions.npz", day=days[-1:], minute=[30], symbol=["ITC"], candidate_score=[score])
        return archive.forecast(tmp_path, "NSE", data, [{"sha256": "dataset"}])

    assert run() == {("2023-01-02", "ITC"): {30: (2, True)}}
    with pytest.raises(ValueError, match="prediction mismatch"):
        run(0.7)
    audit["candidate"]["threshold"] = 0.6
    with pytest.raises(ValueError, match="threshold mismatch"):
        run()
    audit["valid_end"] = days[2]
    with pytest.raises(ValueError, match="dates"):
        run()
    report["order_authority"] = True
    with pytest.raises(ValueError, match="offline archive"):
        run()


def test_disallow_sub_paisa_stressed_exit():
    bars = tape(1)
    bars[:, 3] = 1
    with pytest.raises(ValueError, match="below one paisa"):
        replay({"ITC": (bars, {30: True})})


@pytest.mark.parametrize("day", ["2025-01-02", datetime(2025, 1, 2, 10), 20250102])
def test_reject_non_date_session_boundaries(day):
    with pytest.raises(ValueError, match="exchange date"):
        sim.study("NSE", [(day, {"ITC": (tape(), {30: True})})])
