"""Adjudication fixtures with native clocks, isolated by market and arm."""

import json

import pytest

from scripts.research_discovery import Observation, Point, discover, score
from scripts.verify_independence import REFERENCE, verify_registers


@pytest.mark.parametrize("name", ["india", "forex"])
def test_trigger_independent_recovery(name):
    verify_registers()
    population = json.loads((REFERENCE / "population.json").read_text())[name]
    grid = tuple(Point(*p) for p in population["grid"])
    before, receipt, reviewed = grid
    control = [Observation(*row) for row in population["A"]]
    first = discover(grid, control)
    corrected = discover(grid, [Observation(*row) for row in population["B"]])
    # Never introduce adjudicated events into the input grid.
    ledger = json.loads((REFERENCE / "adjudication.json").read_text())[name]
    truth = dict(zip(grid, map(frozenset, ledger), strict=True))
    assert corrected[before] == corrected[receipt] == frozenset()
    assert corrected[reviewed] == truth[reviewed]
    assert discover(grid, control) == first
    results = score(grid, truth, {"A": first, "B": corrected})
    assert results["A"]["missed"] == 2
    assert results["B"]["missed"] == 1
    assert results["A"]["no_trigger"] == 3
    assert results["B"]["empty_truth"] == 1
    with pytest.raises(ValueError, match="omitted"):
        score(grid, truth, {"A": first, "B": {reviewed: corrected[reviewed]}})
    with pytest.raises(ValueError, match="paired"):
        score(grid, truth, {"B": corrected})


def test_no_candidate_rejection_and_missing_evidence_remain_distinct():
    grid = tuple(Point("FX", "EURUSD", i, i) for i in range(4))
    observations = discover(grid, [Observation("published", "FX", "EURUSD", 0, 0)])
    truth = {p: {"published"} for p in grid}
    status = dict(zip(grid, ("no_candidate", "rejected", "unavailable", "no_outcome"), strict=True))
    report = score(grid, truth, {"A": observations, "B": observations}, states={"A": status, "B": status})
    for state in status.values():
        assert report["B"][state] == 1
    assert report["A"]["opportunities"] == 4
    with pytest.raises(ValueError, match="state"):
        score(grid, truth, {"A": observations, "B": observations}, states={"B": status})


def test_commit_order_excludes_future_receipt_and_venue():
    point = Point("BSE", "EXAMPLE", 100, 7)
    obs = [
        Observation("late", "BSE", "EXAMPLE", 100, 8),
        Observation("peer", "NSE", "EXAMPLE", 100, 6),
        Observation("eligible", "BSE", "EXAMPLE", 100, 7),
    ]
    assert discover((point,), obs)[point] == {"eligible"}
    with pytest.raises(ValueError, match="unique"):
        discover((point, point), obs)
    with pytest.raises(ValueError, match="adjudication"):
        score((point,), {}, {"A": {point: set()}})
