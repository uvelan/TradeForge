"""Release checks for the offline India execution and peer diagnostics."""

from types import SimpleNamespace

import numpy as np
import pytest

from scripts import entry_forecast, india_entry_pipeline, india_entry_study, india_gross_study
from scripts.india_cost_study import Book, cost, friction
from scripts.india_execution_study import timer_label
from scripts.india_protection import CAP_PAISE


def bars():
    b = np.tile([0, 30000, 30010, 29990, 30000, 1000], (360, 1)).astype(np.int64)
    b[:, 0] = np.arange(360)
    return b


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_timer_labels_match_fill_cap_at_each_slip(venue):
    b = bars()

    def affordable(p, slip):
        buy = p + friction(p, slip)
        return buy + cost(venue, buy, buy) <= CAP_PAISE

    for slip in (0, 2, 5):
        boundary = next(p for p in range(CAP_PAISE, 0, -1) if affordable(p, slip))
        for price in (boundary, boundary + 1):
            b[31, 1:5] = price
            book = Book(venue, "timer", slip)
            book.session("2025-07-01", [(30, "A", b, True)])
            value = timer_label(venue, b, 30, slip)
            if price == boundary:
                (trade,) = book.trades
                assert value == pytest.approx(10000 * trade["net"] / trade["buy"])
            else:
                assert book.blocks == {"CAP": 1}
                assert np.isnan(value)


def test_missing_history_distinct_from_supported_quiet_day():
    days = [f"2025-07-{i:02}" for i in range(1, 22)]
    tape = {(d, name): bars() for d in days for name in ("A", "B")}

    def report():
        return india_entry_study.study("NSE", days, tape, days[-1], symbols=["A", "B"])

    quiet = report()
    assert quiet["history_coverage"] and quiet["history_slots"] == {days[-1]: 63}
    assert not quiet["signals"]["combined"]
    assert quiet["books"]["2"]["combined"]["available"]
    del tape[days[10], "A"]
    tape[days[0], "B"][:, 5] = 0
    missing = report()
    assert not missing["history_coverage"] and missing["history_slots"] == {days[-1]: 0}
    for slip in ("2", "5"):
        for arm in ("reclaim", "pullback", "combined"):
            assert not missing["books"][slip][arm]["available"]


def test_narrow_record_and_raw_fills_include_delayed_exit(monkeypatch):
    day = "2025-07-01"
    names = list("ABCDEFG")
    tape = {(day, s): bars() for s in names}
    b = tape[day, "A"]
    b[29, 1:5] = [30000, 30000, 29600, 29600]
    b[30, 1:] = [29600, 29750, 29500, 29750, 2000]
    b[31, 1:5] = 30001
    b[46, 5] = 0
    b[47, 1:5] = 30101

    def load(config, coverage):
        coverage["quarantine"] = []
        return tape

    monkeypatch.setattr(india_entry_pipeline, "load", load)
    model = SimpleNamespace(
        meta=dict(test=day, cutoff=0, tail_cap=0),
        predict=lambda venue, rows: [entry_forecast.Forecast(50, 10, 1, 0)],
    )
    config = dict(venue="BSE", dates=[day], symbols=names, control=names[:-1])
    result = india_entry_pipeline.evaluate(config, model)
    assert result["narrow_choices"] == [dict(day=day, minute=30, symbol="A")]
    assert result["coverage"]["control"] == names[:-1]
    assert result["coverage"]["symbols"] == names
    assert result["coverage"]["peer_slots"][day]["narrow"] > 0
    comparison = india_gross_study.compare("BSE", [day], tape, day, symbols=names)
    assert not comparison["history_coverage"] and comparison["peer_coverage"]
    for slip in (2, 5):
        for ledger in [*result["trades"][slip].values(), comparison["books"][str(slip)]["recovery"]["trades"]]:
            (t,) = ledger
            assert (t["raw_buy"], t["raw_sell"], t["exit"]) == (30001, 30101, 47)
            assert type(t["raw_buy"]) is type(t["raw_sell"]) is int
            assert t["buy"] == t["raw_buy"] + friction(t["raw_buy"], slip)
            assert t["sell"] == t["raw_sell"] - friction(t["raw_sell"], slip)
    b[47:, 5] = 0
    pending = india_entry_pipeline.evaluate(config, model)["books"][2]["reference"]["unresolved"]
    assert pending["raw_buy"] == 30001 and "raw_sell" not in pending
