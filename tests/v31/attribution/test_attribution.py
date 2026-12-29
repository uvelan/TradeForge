"""A complete synthetic grid through independent detection, review and two trading ledgers."""

from dataclasses import replace

import pytest

from research_backend.app.replay.attribution import compare
from research_backend.app.replay.clock import Access, Decision, Delivery, Quote, Request, Tick
from research_backend.app.replay.opportunities import MINUTE, Bar, Grid, Parent, detect
from research_backend.app.replay.opportunities import Quote as ObservationQuote
from research_backend.app.replay.portfolio import Event, Limits
from research_backend.app.replay.reviewers import Bundle, Context, Review

X, Y = 3 * MINUTE, 8 * MINUTE
GRID = Grid("s", ("X", "Y"), X, Y, "calendar", "map", "gen", "clock", "feat", "permission")
ACCESS = Access("s", 0, 25 * MINUTE, True, True, "permission", 0, 25 * MINUTE, 25 * MINUTE, True, True, 1000)
LIMITS = Limits(10_000, 1, 1000, 1000, 1000, 4, 0)


def grid_data():
    bars, quotes = [], []
    sequence = 0
    for minute in range(1, 9):
        t = minute * MINUTE
        for symbol, signal in (("X", X), ("Y", Y)):
            bid = {signal - 2 * MINUTE: (980, 990, 980, 989), signal: (1010, 1020, 1010, 1015)}.get(
                t, (994, 1020, 980, 999)
            )
            sequence += 1
            bars.append(Bar(symbol, t, t, sequence, bid, tuple(v + 2 for v in bid)))
        for symbol in GRID.instruments:
            sequence += 1
            quotes.append(ObservationQuote(symbol, t + 500, t + 501, t + 502, sequence, 1015, 1017))
    return detect(GRID, bars, quotes)


def event(symbol, ms, bid=1000):
    quote = Quote(f"{symbol}-{ms}", ms, ms, Tick(ms, 1), bid, bid + 2, 1000, 1000, True)
    return Event(symbol, Tick(ms, 2), quote, ACCESS)


EVENTS = (
    event("X", X + 3000),
    event("X", X + 3250),
    event("Y", Y + 3000),
    event("Y", Y + 3250),
    event("X", X + 10 * MINUTE, 903),
    event("Y", Y + 10 * MINUTE, 794),
)


def evidence(parent: Parent):
    t = parent.close_ms
    context = Context(1, 2, 994, 999, Tick(t + 2100, 1))

    def review(role, verdict, delay):
        key = parent.formation_id + role
        request = Request(
            key,
            parent.snapshot_digest,
            context.encode(),
            role,
            "task",
            role,
            role,
            "schema",
            "s",
            "permission",
            t,
            t + 2200,
            t + 2300,
            1,
            t + 2400,
            t + MINUTE,
            False,
        )
        receipt = Delivery(
            key, role, "permission", t + delay - 100, Tick(t + delay - 50, 1), Tick(t + delay, 2), verdict
        )
        return Review(request, receipt, cost_cents=2)

    return Bundle(
        context, review("trend", "SKIP" if parent.instrument == "X" else "PASS", 2800), review("quality", "PASS", 4000)
    )


COVERAGE = grid_data()
BUNDLES = {p.formation_id: evidence(p) for p in COVERAGE.parents}


def test_isolated_gain_and_paired_session_loss():
    result = compare(COVERAGE, EVENTS, LIMITS, BUNDLES)
    assert result.assessed == result.expected == 12
    assert [p.instrument for p in COVERAGE.parents] == ["X", "Y"]
    assert [row.delta_cents for row in result.matched] == [109, 0]
    assert result.matched[1].reference.net_cents == -218
    assert [r.reason for r in result.reference.report.results] == ["STOP", "SLOTS"]
    assert [r.reason for r in result.candidate.report.results] == ["SKIP", "STOP"]
    assert result.paired_delta_cents == -109
    assert result.candidate.compute_cents == 4
    assert result.after_compute_delta_cents == -113
    assert result.candidate.reviews[0].visible_delay_ms == 2800
    assert result.candidate.participation == result.reference.participation == 1
    assert compare(COVERAGE, EVENTS[::-1], LIMITS, BUNDLES) == result


def test_matched_model_selection_ignores_the_shared_delay():
    result = compare(COVERAGE, EVENTS, LIMITS, BUNDLES, reference="matched")
    assert result.matched[0].delta_cents == 109
    assert result.reference.reviews[0].verdict == "PASS"
    assert result.candidate.reviews[0].verdict == "SKIP"
    assert result.reference.reviews[0].visible_delay_ms == result.candidate.reviews[0].visible_delay_ms


def test_wait_only_explains_missed_touch_and_does_not_cost_a_model_call():
    wait = compare(COVERAGE, EVENTS, LIMITS, BUNDLES, candidate="wait_quality")
    selection = compare(COVERAGE, EVENTS, LIMITS, BUNDLES, reference="wait_quality", candidate="quality")
    assert wait.paired_delta_cents == 109 and wait.candidate.compute_cents == 0
    assert wait.candidate.participation == 0
    assert selection.paired_delta_cents == 0 and selection.after_compute_delta_cents == -4


def test_delivery_gap_excludes_one_match_and_dependent_session_only():
    key = COVERAGE.parents[0].formation_id
    old = BUNDLES[key]
    bundles = {**BUNDLES, key: replace(old, trend=replace(old.trend, delivery=None))}
    result = compare(COVERAGE, EVENTS, LIMITS, bundles)
    assert result.candidate.reviews[0].verdict == "MISSING"
    assert result.matched[0].exclusion == "DELIVERY" and result.matched[0].delta_cents is None
    assert result.matched[1].delta_cents == 0
    assert result.paired_delta_cents is result.after_compute_delta_cents is None
    assert result.candidate.report.cash_cents is None


def test_missing_observation_blocks_session_comparison():
    partial = detect(GRID, COVERAGE.bars, COVERAGE.quotes[:-1])
    key = partial.parents[0].formation_id
    result = compare(partial, EVENTS, LIMITS, {key: BUNDLES[key]})
    assert result.exclusion == "INCOMPLETE_GRID" and result.paired_delta_cents is None


def test_overlay_isolation():
    created = []

    def factory(name):
        calls = []
        created.append(calls)

        def overlay(check):
            calls.append(check)
            return Decision("DENIED", "OVERLAY") if name == "trend" else Decision("PROVEN", "OK")

        return overlay

    result = compare(COVERAGE, EVENTS, LIMITS, BUNDLES, overlay_factory=factory)
    assert len(created) == 6 and all(created)
    assert result.candidate.report.results[1].reason == "OVERLAY"


def test_protect_snapshot_and_publication_cutoff():
    bad = replace(COVERAGE, observations=COVERAGE.observations[1:])
    with pytest.raises(ValueError, match="coverage"):
        compare(bad, EVENTS, LIMITS, BUNDLES)
    with pytest.raises(ValueError, match="detection"):
        compare(COVERAGE, (event("X", X + 1999), *EVENTS), LIMITS, BUNDLES)
    with pytest.raises(ValueError, match="snapshot"):
        compare(COVERAGE, EVENTS, LIMITS, dict(zip(BUNDLES, reversed(BUNDLES.values()), strict=True)))


def test_missed_winner_and_flat_control():
    tape = (*EVENTS[:4], event("X", X + 10 * MINUTE, 1303), EVENTS[-1])
    selected = compare(COVERAGE, tape, LIMITS, BUNDLES)
    assert selected.missed_winners == (COVERAGE.parents[0].formation_id,)
    flat = compare(COVERAGE, tape, LIMITS, BUNDLES, candidate="flat")
    assert flat.candidate.report.cash_cents == LIMITS.capital_cents and flat.candidate.participation == 0
    assert flat.paired_delta_cents == -291


@pytest.mark.parametrize("name", ["immediate", "trend", "matched", "wait_trend", "quality", "wait_quality"])
def test_latency_matches_reference_at_venue_cutoff(name):
    grid = replace(GRID, first_close_ms=Y, instruments=("Y",))
    coverage = detect(
        grid, [b for b in COVERAGE.bars if b.instrument == "Y"], [q for q in COVERAGE.quotes if q.instrument == "Y"]
    )
    (parent,) = coverage.parents
    origin = Y + 4000
    access = replace(ACCESS, cutoff_ms=origin + 1000)
    tape = tuple(
        replace(event("Y", origin + dt, bid), access=access) for dt, bid in ((800, 1000), (900, 1000), (950, 903))
    )
    result = compare(
        coverage, tape, replace(LIMITS, latency_ms=100), {parent.formation_id: evidence(parent)}, candidate=name
    )
    assert result.paired_delta_cents == 0
    for branch in (result.reference, result.candidate):
        (trade,) = branch.report.results
        assert trade.net_cents == -109 and trade.entry_ms == origin + 900 and trade.reason == "STOP"
    assert result.matched[0].delta_cents == 0


def test_independent_exposure_studies_have_no_review_dependency():
    limits = replace(LIMITS, capital_cents=7000)
    hold = compare(COVERAGE, EVENTS, limits, {}, candidate="hold_only")
    assert hold.paired_delta_cents == 0 and hold.candidate.report == hold.reference.report
    full = compare(COVERAGE, EVENTS, limits, {}, reference="hold_only", candidate="full")
    assert full.reference.report == hold.candidate.report
    assert [r.reason for r in full.candidate.report.results] == ["RISK_GROSS_LIMIT", "RISK_GROSS_LIMIT"]
    assert full.reference.compute_cents == full.candidate.compute_cents == 0
    assert full.paired_delta_cents == full.after_compute_delta_cents == 109
    assert [row.delta_cents for row in full.matched] == [109, 218]
    assert full == compare(COVERAGE, EVENTS, limits, BUNDLES, reference="hold_only", candidate="full")
