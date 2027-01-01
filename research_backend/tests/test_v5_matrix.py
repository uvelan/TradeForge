from copy import deepcopy
from pathlib import Path

import pytest
from test_v5_fx_evaluation import plan, sealed
from test_v5_india_arms import trial
from test_v5_india_intraday import MINUTE, START, tape, tick

from research_backend.app.fx_news import evaluation as fx
from research_backend.app.intraday_views import compare as intraday
from research_backend.app.research_agent import digest
from scripts.model_evaluation.counterfactual import Opportunity, compare
from scripts.model_evaluation.india import arms as india
from scripts.research_matrix import CASES, receipts, selection


def reconcile(left, right):
    for market, report in (("INDIA", left), ("FX", right)):
        payload = deepcopy(report)
        seal = payload.pop("digest")
        if (
            digest(payload) != seal
            or report["market"] != market
            or report["status"] != "HOLD"
            or set(report["arms"]) != set("ABCDE")
            or not report["ledger"]
        ):
            raise ValueError("Changed or missing study")
    return "HOLD"


def test_two_frozen_receipts_no_pooled_result(monkeypatch, tmp_path):
    grid, rows, truth = trial(monkeypatch)
    left = india.report(grid, rows, truth, india.pins(rows))
    grid, rows, truth = sealed()
    d = plan()
    right = fx.evaluate(grid, rows, truth, design=d, registered=fx.pins(grid, rows, d), registry=tmp_path)
    assert reconcile(left, right) == "HOLD"
    for invalid in (left, dict(right, arms={}), dict(right, missed_by_all=999)):
        with pytest.raises(ValueError):
            reconcile(left, invalid)


def test_counterfactual_independent_cooldown_and_unpriced_exposure():
    rows = tuple(
        Opportunity(origin=str(t), at=t, release=t + 2, eligible=t != 4, net_minor=None if t == 2 else 1)
        for t in range(1, 5)
    )
    pair = compare(rows, {"1"})
    assert pair["population"] == 4 and pair["prefilter"] == 3
    assert tuple(pair["incumbent"].values()) == ("accepted", "occupied", "accepted", "blocked")
    assert tuple(pair["challenger"].values()) == ("veto", "unpriced", "occupied", "blocked")
    with pytest.raises(ValueError):
        compare(rows + rows[:1], set())


def test_incumbent_cannot_dispatch_a_detector(monkeypatch):
    from research_backend.app.market_evidence import india as detectors

    data = tape(ticks=(tick(START + 35 * MINUTE + 100), tick(START + 50 * MINUTE + 50)))
    saved = intraday(data)
    monkeypatch.setattr(detectors, "assess", lambda *_: pytest.fail("Detector reached from protection"))
    assert intraday(data) == saved


def test_execution_trace_refuses_a_partial_or_skipped_suite(tmp_path):
    assert len(CASES) == 100
    assert selection(Path(__file__).resolve().parents[2])
    path = tmp_path / "incomplete.xml"
    for child in ("", "<skipped/>"):
        path.write_text(
            '<testsuite><testcase classname="test_v5_arms" name="test_one">' + child + "</testcase></testsuite>"
        )
        with pytest.raises(ValueError):
            receipts(path)
