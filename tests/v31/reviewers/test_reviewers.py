"""Reviewer controls over synthetic, non-executable observations."""

from dataclasses import dataclass, replace

import pytest

from research_backend.app.replay.clock import Access, Quote, Request, Tick
from research_backend.app.replay.opportunities import MINUTE, Bar, Parent
from research_backend.app.replay.reviewers import POLICIES, Bundle, Context, Review, policy, trend_rule
from research_backend.app.replay.reviewers.queue import Job, schedule, service_ranking

T = 70 * MINUTE
P = Parent("p", "X", T, "BUY", 95, 100, True, "digest")
C = Context(3, 5, 98, 99, Tick(T + 50, 1))


@dataclass(frozen=True)
class Touch:
    tick: Tick
    quote: Quote
    access: Access = Access("s", T, T + 100_000, True, True, "v", T, T + 100_000, T + 100_000, True, True, 1000)


def touch(offset=1800):
    at = T + offset
    return Touch(Tick(at, 20), Quote("q", at, at, Tick(at, 10), 100, 101, 1000, 1000, True))


def job(model, order):
    request = Request(
        model,
        P.snapshot_digest,
        C.encode(),
        model,
        "task",
        model,
        model,
        "v1",
        "s",
        "v",
        T,
        T + 60,
        T + 100,
        order,
        T + 100,
        T + 60_000,
        False,
    )
    return Job(request, service_ms=1000, publication_ms=50, polling_ms=100)


A, B = job("a", 1), job("b", 2)
FIRST, SECOND = schedule((A, B), capacity=2)
BUNDLE = Bundle(C, FIRST.review, SECOND.review)


def apply(name, bundle=BUNDLE, event=None):
    return policy(name, {"p": bundle})(P, event or touch())


@pytest.mark.parametrize(
    ("side", "ctx", "result"),
    [
        ("BUY", C, "PASS"),
        ("SELL", C, "SKIP"),
        ("SELL", Context(-2, -1, 100, 98, C.available), "PASS"),
        ("BUY", replace(C, move15=0), "SKIP"),
        ("BUY", replace(C, move60=-1), "SKIP"),
        ("BUY", replace(C, middle_open=C.middle_close), "SKIP"),
        ("BUY", replace(C, move15=None), "UNAVAILABLE"),
        ("BUY", replace(C, move60=True), "UNAVAILABLE"),
        ("BUY", replace(C, middle_close=-1), "UNAVAILABLE"),
    ],
)
def test_exact_points(side, ctx, result):
    assert trend_rule(side, ctx) == result


def test_reconstruct_frozen_context():
    record = {
        "facts": {"bars": [{}, {"open": 98, "close": 99}, {}]},
        "context": {"changes": {"move_15m": 3, "move_60m": 5}},
    }
    assert Context.from_source(record, C.available) == C
    assert trend_rule("BUY", Context.from_source({}, C.available)) == "UNAVAILABLE"
    bars = tuple(
        Bar("X", T - n * MINUTE, T - n * MINUTE, i, (98, 110, 90, value), (99, 111, 91, value + 1))
        for i, (n, value) in enumerate([(60, 95), (15, 97), (1, 99), (0, 100)], 1)
    )
    correction = replace(bars[0], sequence=5, published_ms=T + 51, correction="r", bid=(98, 110, 90, 106))
    assert Context.from_bars(P, (*bars, correction), C.available) == C
    assert Context.from_bars(P, bars[1:], C.available).move60 is None


def test_abstention_changes_only_model():
    abstain = Review(FIRST.review.request, replace(FIRST.review.delivery, verdict="SKIP"))
    branch = replace(BUNDLE, trend=abstain)
    assert [name for name in POLICIES if apply(name) != apply(name, branch)] == ["trend"]
    assert apply("trend", branch).reason == "SKIP"
    assert apply("matched", branch).status == "PROVEN"
    assert apply("wait_trend", branch).status == "PROVEN"
    assert apply("quality").reason == "NOT_DELIVERED_YET"
    assert apply("quality", event=touch(2400)).status == "PROVEN"


def test_missing_is_not_an_abstention_or_delivered_opinion():
    missing = replace(BUNDLE, trend=Review(FIRST.review.request, None))
    assert all(apply(name, missing).status == "UNKNOWN" for name in ("trend", "matched", "wait_trend"))
    assert apply("immediate", missing).status == "PROVEN"
    assert apply("gap", missing).status == "PROVEN"
    assert apply("immediate", event=touch(49)).reason == "WAIT_CONTEXT"
    assert apply("immediate", event=touch(50)).status == "PROVEN"
    stale = replace(BUNDLE, context=replace(C, move15=-1))
    assert apply("matched", stale).reason == "FROZEN_INPUTS"
    assert apply("immediate", stale).reason == "RULE_SKIP"


def test_delay_follows_order_not_model():
    reverse = schedule((job("a", 2), job("b", 1)), capacity=2)
    swapped = Bundle(C, reverse[1].review, reverse[0].review)
    assert [apply(name).status for name in ("trend", "quality")] == ["PROVEN", "DENIED"]
    assert [apply(name, swapped).status for name in ("trend", "quality")] == ["DENIED", "PROVEN"]
    for row in (FIRST, SECOND, *reverse):
        assert row.delays["service"] == 1000
        assert sum(row.delays.values()) == row.review.delivery.first_visible.ms - T
    assert SECOND.delays == dict(inputs=60, enqueue=40, queue=1000, service=1000, publication=50, polling=100)
    assert SECOND.missed_stage(touch(900).tick) == "queue"
    assert SECOND.missed_stage(touch().tick) == "service"
    assert FIRST.missed_stage(touch().tick) is None
    assert service_ranking(((FIRST, SECOND),)) is None
    assert service_ranking(((FIRST, SECOND), reverse)) is None


@pytest.mark.parametrize(
    ("jobs", "capacity", "reason"),
    [
        ((A, B), 1, "QUEUE_FULL"),
        ((replace(A, service_ms=60_000), B), 2, "EXPIRED"),
        ((A, replace(B, polling_ms=58_000)), 2, "EXPIRED"),
        ((A, replace(B, timeout_ms=1)), 2, "TIMEOUT"),
    ],
)
def test_no_late_release(jobs, capacity, reason):
    _, failed = schedule(jobs, capacity=capacity)
    assert failed.discard == reason and failed.review.delivery.verdict == "INVALID"
    branch = replace(BUNDLE, quality=failed.review)
    for name in ("quality", "wait_quality"):
        assert apply(name, branch, touch(59_999)).status == "DENIED"
        assert apply(name, branch, touch(60_000)).reason == "REVIEW_EXPIRED"
