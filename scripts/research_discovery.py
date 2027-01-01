"""Offline discovery comparison. Truth is joined only after both arms have run."""

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Point:
    scope: str
    subject: str
    cutoff: int
    committed: int


@dataclass(frozen=True)
class Observation:
    event: str
    scope: str
    subject: str
    usable: int
    committed: int


def discover(grid: tuple[Point, ...], observations: list[Observation]) -> dict[Point, frozenset[str]]:
    """Input is one arm's independently available observations, never the scoring ledger."""
    if not grid or len(set(grid)) != len(grid):
        raise ValueError("A nonempty grid of unique decision points is required")
    return {
        point: frozenset(
            row.event for row in observations
            if (row.scope, row.subject) == (point.scope, point.subject)
            and row.usable <= point.cutoff and row.committed <= point.committed
        )
        for point in grid
    }


def score(grid, truth, arms, *, states=None):
    """Count event opportunities per point, keeping empty and missing-output cases distinct."""
    points = set(grid)
    if not points or len(points) != len(grid) or set(truth) != points or not arms:
        raise ValueError("Incomplete or inconsistent adjudication")
    if set(arms) != {"A", "B"}:
        raise ValueError("Expected both paired discovery controls")
    if states is not None:
        permitted = {"no_candidate", "rejected", "unavailable", "no_outcome", "measured"}
        if set(states) != set(arms) or any(
            set(row) != points or not set(row.values()) <= permitted for row in states.values()
        ):
            raise ValueError("Incomplete or unknown decision state")
    if any(set(output) != points for output in arms.values()):
        raise ValueError("Arm silently omitted a decision point")
    result = {}
    for name, output in arms.items():
        counts = Counter()
        for point in grid:
            if states is not None:
                counts[states[name][point]] += 1
            actual = output[point]
            expected = truth[point]
            counts.update(
                opportunities=len(expected),
                recovered=len(expected & actual),
                missed=len(expected - actual),
                false_alarms=len(actual - expected),
                no_trigger=int(not actual),
                empty_truth=int(not expected),
            )
        result[name] = dict(counts)
    return result
