"""Offline, paired FX policy comparisons over one frozen session."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..clock import Decision
from ..exposure import Guard
from ..opportunities import Coverage, Parent, detect
from ..portfolio import Event, Limits, Overlay, Report, Result, simulate
from ..reviewers import Bundle, policy, trend_rule

type OverlayFactory = Callable[[str], Overlay | None]


@dataclass(frozen=True)
class ReviewEvidence:
    parent: str
    verdict: str
    finish_delay_ms: int | None
    visible_delay_ms: int | None
    compute_cents: int | None


@dataclass(frozen=True)
class Branch:
    name: str
    report: Report
    reviews: tuple[ReviewEvidence, ...]

    @property
    def participation(self) -> int:
        return sum(r.status == "settled" for r in self.report.results)

    @property
    def compute_cents(self) -> int | None:
        # Each supplied model request is costed once, including skipped and unused decisions.
        charges = [r.compute_cents for r in self.reviews]
        return None if None in charges else sum(c for c in charges if c is not None)


@dataclass(frozen=True)
class Match:
    reference: Result
    candidate: Result
    delta_cents: int | None
    exclusion: str | None


@dataclass(frozen=True)
class Comparison:
    expected: int
    assessed: int
    matched: tuple[Match, ...]
    reference: Branch
    candidate: Branch
    paired_delta_cents: int | None
    exclusion: str | None

    @property
    def missed_winners(self) -> tuple[str, ...]:
        return tuple(
            m.reference.parent
            for m in self.matched
            if m.exclusion is None
            and m.reference.net_cents is not None
            and m.reference.net_cents > 0
            and m.candidate.status == "no_trade"
        )

    @property
    def after_compute_delta_cents(self) -> int | None:
        left, right = self.reference.compute_cents, self.candidate.compute_cents
        if left is None or right is None or self.paired_delta_cents is None:
            return None
        return self.paired_delta_cents + left - right


def _evidence(name: str, parent: Parent, bundle: Bundle | None) -> ReviewEvidence:
    key = parent.formation_id
    if name in ("gap", "flat", "hold_only", "full"):
        return ReviewEvidence(key, "NOT_REQUIRED", None, None, 0)
    model = name in ("trend", "quality")
    if bundle is None:
        return ReviewEvidence(key, "MISSING", None, None, None if model else 0)
    if name == "immediate":
        lag = bundle.context.available.ms - parent.close_ms
        return ReviewEvidence(key, trend_rule(parent.side, bundle.context), None, lag, 0)
    record = bundle.quality if name in ("quality", "wait_quality") else bundle.trend
    request, delivery = record.request, record.delivery
    cost = record.cost_cents if model else 0
    if delivery is None:
        return ReviewEvidence(key, "MISSING", None, None, cost)
    if (request.request_id, request.consumer, request.permission) != (
        delivery.request_id,
        delivery.consumer,
        delivery.permission,
    ):
        return ReviewEvidence(key, "MISMATCH", None, None, cost)
    verdict = delivery.verdict
    if delivery.error is not None:
        verdict = "INVALID"
    elif delivery.first_visible.ms >= request.expiry_ms:
        verdict = "LATE"
    elif name == "matched" and verdict != "INVALID":
        aligned = (
            request.inputs == bundle.context.encode()
            and parent.close_ms <= bundle.context.available.ms <= request.requested_ms
        )
        verdict = trend_rule(parent.side, bundle.context) if aligned else "FROZEN_INPUTS"
    elif name.startswith("wait_") and verdict != "INVALID":
        verdict = "IGNORED"
    return ReviewEvidence(
        key, verdict, delivery.finished_ms - parent.close_ms, delivery.first_visible.ms - parent.close_ms, cost
    )


def _validate(coverage: Coverage, events: tuple[Event, ...], bundles: Mapping[str, Bundle]) -> None:
    grid = coverage.grid
    if detect(grid, coverage.bars, coverage.quotes) != coverage:
        raise ValueError("unverified formation coverage")
    parents = {p.formation_id: p for p in coverage.parents}
    identities = set()
    for key, bundle in bundles.items():
        parent = parents.get(key)
        for review in (bundle.trend, bundle.quality):
            r = review.request
            identity = (r.consumer, r.request_id)
            if identity in identities:
                raise ValueError("duplicate review request")
            identities.add(identity)
            if (
                parent is None
                or r.snapshot_digest != parent.snapshot_digest
                or r.close_ms != parent.close_ms
                or r.requested_ms < parent.close_ms + grid.delay_ms
                or r.session != grid.session
                or r.permission != grid.permission
            ):
                raise ValueError("review outside frozen snapshot")
    for event in events:
        if event.access.session != grid.session or event.instrument not in grid.instruments:
            raise ValueError("event outside frozen session")
        # A formation cannot affect proposals (or be invalidated) before its detection tick.
        if any(
            p.instrument == event.instrument and p.close_ms <= event.tick.ms < p.close_ms + grid.delay_ms
            for p in parents.values()
        ):
            raise ValueError("acting tick before detection")


def compare(
    coverage: Coverage,
    events: tuple[Event, ...],
    limits: Limits,
    bundles: Mapping[str, Bundle],
    *,
    reference: str = "gap",
    candidate: str = "trend",
    overlay_factory: OverlayFactory | None = None,
) -> Comparison:
    """Compare candidate minus reference. Inputs are synthetic, complete acting ticks after detection.

    Each isolated parent starts with identical free capacity. The two chronological runs
    instead carry their own ledger across parents. The two exposure studies use their own
    guard. For other policies overlay_factory must return a fresh overlay per invocation.
    Trading cash already includes fees and slippage. Compute charges are reported separately.
    """
    frozen = dict(bundles)
    _validate(coverage, events, frozen)

    def run(name: str, parents: tuple[Parent, ...], tape: tuple[Event, ...]) -> Report:
        overlay: Overlay | None
        if name in ("hold_only", "full"):
            overlay = Guard("full" if name == "full" else "hold_only", name)
            reviewer = "gap"
        else:
            overlay = overlay_factory(name) if overlay_factory else None
            reviewer = name
        evaluate = policy(reviewer, frozen, latency_ms=limits.latency_ms) if reviewer != "flat" else None

        def check(parent: Parent, event: Event) -> Decision:
            if evaluate is None:
                return Decision("DENIED", "NO_ACTION")
            if event.access.permission != coverage.grid.permission:
                return Decision("DENIED", "PERMISSION")
            return evaluate(parent, event)

        return simulate(parents, tape, limits, review=check, overlay=overlay)

    def branch(name: str) -> Branch:
        report = run(name, coverage.parents, events)
        ordered = sorted(coverage.parents, key=lambda p: (p.close_ms, p.instrument))
        evidence = tuple(_evidence(name, p, frozen.get(p.formation_id)) for p in ordered)
        return Branch(name, report, evidence)

    left, right = branch(reference), branch(candidate)
    matched = []
    for parent in sorted(coverage.parents, key=lambda p: (p.close_ms, p.instrument)):
        tape = tuple(e for e in events if e.instrument == parent.instrument and e.tick.ms >= parent.close_ms)
        (a,) = run(reference, (parent,), tape).results
        (b,) = run(candidate, (parent,), tape).results
        if a.net_cents is None or b.net_cents is None:
            matched.append(Match(a, b, None, a.reason if a.net_cents is None else b.reason))
        elif a.interrupted or b.interrupted:
            matched.append(Match(a, b, None, "INTERRUPTED"))
        else:
            matched.append(Match(a, b, b.net_cents - a.net_cents, None))

    cash_a, cash_b = left.report.cash_cents, right.report.cash_cents
    delta = None
    exclusion = None
    if coverage.expected != coverage.assessed:
        exclusion = "INCOMPLETE_GRID"
    elif cash_a is None or cash_b is None:
        exclusion = "UNKNOWN_SESSION"
    elif left.report.interrupted or right.report.interrupted:
        exclusion = "INTERRUPTED"
    else:
        delta = cash_b - cash_a
    return Comparison(coverage.expected, coverage.assessed, tuple(matched), left, right, delta, exclusion)
