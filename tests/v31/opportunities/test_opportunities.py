"""Synthetic M1 streams only."""

from dataclasses import replace

import pytest

from research_backend.app.replay.opportunities import Bar, Branch, Grid, Quote, detect, dispositions, replay

CLOSE = 180_000
GRID = Grid("s", ("X",), CLOSE, CLOSE, "ca", "map", "gen", "clock", "feat", "perm", ("Y",))
QUOTE = Quote("X", CLOSE, CLOSE + 1, CLOSE + 2, 4, 110, 112, (("Y", "1"),))


def bar(n, low):
    bid = (low, low + 5, low, low + 1)
    return Bar("X", n * 60_000, n * 60_000, n, bid, tuple(x + 2 for x in bid))


BARS = (bar(1, 90), bar(2, 95), bar(3, 100))


def test_busy_books_cannot_hide_a_formation():
    report = detect(GRID, BARS, [QUOTE])
    (parent,) = report.parents
    assert (parent.side, parent.low, parent.high, parent.away) == ("BUY", 95, 100, True)
    branches = [Branch(name, "v1", "occupied") for name in ("alpha", "beta")] + [Branch("free", "v2")]
    rows = dispositions(parent, branches)
    assert [row["eligible"] for row in rows] == [False, False, True]
    assert {row["formation_id"] for row in rows} == {parent.formation_id}
    assert rows[0]["blocked_reason"] == "occupied"
    assert rows[-1]["revision"] == "v2"
    with pytest.raises(ValueError):
        dispositions(parent, [branches[0]] * 2)


def test_grid_counts_missing_separately_from_known_zero_and_closure():
    grid = replace(GRID, instruments=("X", "Z"), last_close_ms=CLOSE + 60_000, closures=(CLOSE + 60_000,))
    missing = detect(grid, BARS[:-1], [QUOTE])
    assert [o.status for o in missing.observations] == ["MISSING", "MISSING", "CLOSED", "CLOSED"]
    assert missing.assessed == 0 and missing.expected == 2 and not missing.parents
    touching = detect(grid, (*BARS[:2], bar(3, 95)), [QUOTE])
    assert touching.assessed == 1 and touching.observations[0].status == "NO_SIGNAL" and not touching.parents


def test_sell_at_edge_is_a_formation_without_away():
    last = replace(bar(3, 80), bid=(80, 85, 80, 85), ask=(82, 87, 82, 87))
    (parent,) = detect(GRID, (*BARS[:2], last), [QUOTE]).parents
    assert (parent.side, parent.low, parent.high, parent.away) == ("SELL", 85, 90, False)


@pytest.mark.parametrize(
    ("bars", "quotes", "expected"),
    [
        (BARS[1:], [QUOTE], "WARMUP"),
        ((*BARS[:2], replace(BARS[-1], closed=False)), [QUOTE], "INVALID"),
        ((*BARS[:2], replace(BARS[-1], ask=(1, 5, 1, 2))), [QUOTE], "INVALID"),
        (BARS, [replace(QUOTE, peers=())], "UNAVAILABLE"),
        (BARS, [replace(QUOTE, received_ms=CLOSE - 1)], "INVALID"),
        (BARS, [replace(QUOTE, published_ms=CLOSE + 2001)], "MISSING"),
        (BARS, [], "MISSING"),
    ],
)
def test_non_assessments(bars, quotes, expected):
    report = detect(GRID, bars, quotes)
    assert report.observations[0].status == expected and report.assessed == 0


def test_late_correction_preserves_first_snapshot_and_changes_next_window():
    grid = replace(GRID, last_close_ms=CLOSE + 60_000)
    bars = (*BARS, replace(bar(4, 110), sequence=6))
    quotes = [QUOTE, replace(QUOTE, observed_ms=240_000, received_ms=240_001, published_ms=240_002, sequence=7)]
    initial = detect(grid, bars, quotes)
    correction = replace(bar(2, 106), correction="r1", sequence=5, published_ms=CLOSE + 2001)
    changed = detect(grid, (*bars, correction), quotes)
    assert changed.observations[0] == initial.observations[0]
    assert changed.observations[1].status == "NO_SIGNAL" and len(initial.parents) == 2
    assert changed.export() == detect(grid, reversed((*bars, correction)), reversed(quotes)).export()
    assert replay(changed.export()) == changed
    with pytest.raises(ValueError, match="mismatch"):
        replay(changed.export().replace(b"NO_SIGNAL", b"MISSING"))


@pytest.mark.parametrize("field", ["mapping", "calendar", "clock", "permission", "feature", "generation"])
def test_revision_changes_snapshot_only(field):
    (before,) = detect(GRID, BARS, [QUOTE]).parents
    (after,) = detect(replace(GRID, **{field: "new"}), BARS, [QUOTE]).parents
    assert before.formation_id == after.formation_id and before.snapshot_digest != after.snapshot_digest


@pytest.mark.parametrize(
    "quote",
    [replace(QUOTE, bid=111), replace(QUOTE, peers=(("Y", "new"),)), replace(QUOTE, published_ms=CLOSE + 2_000)],
)
def test_snapshot_reuse_requires_identical_evidence(quote):
    assert (
        detect(GRID, BARS, [QUOTE]).parents[0].snapshot_digest != detect(GRID, BARS, [quote]).parents[0].snapshot_digest
    )


def test_source_order_is_required():
    with pytest.raises(ValueError, match="stream"):
        detect(GRID, BARS, [replace(QUOTE, sequence=3)])
    with pytest.raises(ValueError, match="revision"):
        detect(GRID, (*BARS, replace(BARS[-1], sequence=5, published_ms=CLOSE + 10)), [QUOTE])
