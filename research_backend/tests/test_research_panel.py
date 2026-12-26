import pytest
from scripts.research_panel import compare, panel


def point(day, symbol="A", outcome=100, **changes):
    return dict(dict(day=str(day), at=day*100, until=day*100+10, symbol=symbol, x=[1,2,3,4,1],
                     reason=None, eligible=True, native=True, sector=symbol, turnover=10000,
                     cost=5, y=outcome, stress=-10), **changes)


def test_same_budget_tie_stress_and_missing_label():
    rows = [point(1),point(2,"B",200),point(2),point(2,"C",None,eligible=False,reason="Inside range")]
    data = compare(rows)
    assert data["missing"] == 1 and data["exclusions"] == {"Inside range":1}
    fold = data["folds"][0]
    assert fold["status"] == "CONSTANT" and fold["support"] == 2
    assert fold["results"]["no_action"]["trades"] == 0
    assert fold["results"]["mean"]["net_paise"] == 100
    assert fold["results"]["linear"]["stress_failed"]
    assert compare(rows[::-1]) == data


def test_rejects_leaks_and_duplicates():
    with pytest.raises(ValueError):
        compare([point(1,until=201),point(2)])
    with pytest.raises(ValueError):
        compare([point(1),point(1)])
    assert compare([point(1),point(2,eligible=False)])["folds"][0]["status"] == "EMPTY"


def test_unpriced_native_signal_keeps_the_slot_and_withholds_economics():
    signal = dict(at=300, move_bp=2, range_bp=1, volume_ratio=2, break_bp=5, side="BUY")
    raw = dict(day="3", symbol="A", sector="Tech", signal=signal, reason="Unpriced")
    blocked = dict(raw, symbol="C", reason="Prior execution unresolved")
    loser = dict(raw, symbol="B", reason="Portfolio concentration",
                 counterfactual=dict(exit_ms=310, net=900, stressed=700, fees={"brokerage": 2},
                                     slippage=1, entry=100, exit=1003, quantity=1))
    rows = panel({"rows": [loser, blocked, raw]})
    assert [(r["eligible"], r["native"]) for r in rows] == [(True, True), (True, False), (False, False)]
    report = compare([point(1), point(2), *rows], boosted_model=True)
    assert report["priced_eligible"] == 3 and report["unpriced_eligible"] == 1
    assert "Unpriced" not in report["exclusions"]
    fold, = report["folds"]
    assert fold["support"] == 2 and fold["missing"] == 1
    assert fold["benchmark_status"] == "WITHHELD_UNPRICED" and "xgboost" not in fold["results"]
    for name in ("native", "mean", "linear"):
        result = fold["results"][name]
        assert (result["selected"], result["unresolved"], result["trades"]) == (1, 1, 0)
        assert result["net_paise"] is result["drawdown_paise"] is result["stress_failed"] is None
    assert fold["results"]["no_action"]["net_paise"] == 0


def test_only_training_excludes_unpriced_and_selected_unknowns_never_backfill():
    prior = [point(1, outcome=0, x=[0]), point(1, "B", 100, x=[1]), point(1, "C", None, until=None)]
    test = [point(2, "A", 70, x=[1]), point(2, "Z", None, until=None, x=[5])]
    fold, = compare(prior + test)["folds"]
    assert fold["train"] == 2 and fold["support"] == 2
    assert fold["results"]["mean"]["net_paise"] == 70
    assert fold["results"]["linear"]["unresolved"] == 1
    assert fold["results"]["linear"]["net_paise"] is None
    assert compare(prior + test[::-1])["folds"] == [fold]


def test_drawdown_nets_same_exit_and_orders_by_realized_time():
    rows = [point(1), point(2, "A", 100, until=230), point(2, "B", -100, until=230),
            point(2, "C", -40, until=220), point(2, "D", 10, until=210)]
    results = compare(rows, slots=4)["folds"][0]["results"]
    for name in ("native", "mean", "linear"):
        assert results[name]["net_paise"] == -30
        assert results[name]["drawdown_paise"] == 40
    assert compare(rows[::-1], slots=4)["folds"][0]["results"] == results


def test_missing_predictors_withhold_fold_instead_of_reallocating_slots():
    rows = [point(1), point(2, x=[None]), point(2, "B")]
    fold, = compare(rows)["folds"]
    assert fold["status"] == "MISSING_FEATURES" and fold["support"] == 2
    assert not fold["results"]
