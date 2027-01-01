"""Adjudication fixtures with native clocks, isolated by market and arm."""

import pytest

from scripts.research_discovery import Observation, Point, discover, score


@pytest.mark.parametrize(
    ("scope", "subject", "original", "recovered", "missed"),
    [
        ("NSE", "EXAMPLE", "*", "filing", "notice"),
        ("FX", "EURUSD", "unknown-leg", "eur-release", "usd-release"),
    ],
)
def test_trigger_independent_recovery(scope, subject, original, recovered, missed):
    before = Point(scope, subject, 100, 1)
    receipt = Point(scope, subject, 100, 2)
    reviewed = Point(scope, subject, 101, 3)
    grid = (before, receipt, reviewed)
    control = [Observation(recovered, scope, original, 100, 1)]
    first = discover(grid, control)
    corrected = discover(grid, control + [Observation(recovered, scope, subject, 101, 3)])
    # Delayed identity resolution cannot add evidence to an earlier decision.
    assert corrected[before] == corrected[receipt] == frozenset()
    assert corrected[reviewed] == {recovered}
    assert discover(grid, control) == first
    truth = {before: set(), receipt: {missed}, reviewed: {recovered}}
    results = score(grid, truth, {"A": first, "B": corrected})
    assert results["A"]["missed"] == 2
    assert results["B"]["missed"] == 1
    assert results["A"]["no_trigger"] == 3
    assert results["B"]["empty_truth"] == 1
    with pytest.raises(ValueError, match="omitted"):
        score(grid, truth, {"B": {reviewed: {recovered}}})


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
