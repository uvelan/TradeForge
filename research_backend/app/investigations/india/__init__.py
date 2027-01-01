"""Advisory India notes. Reads existing case results and never starts a model or writes a review."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field

from ...contracts_v2 import ID, Record, Snapshot, Stamp
from ...india_filings import Document, Interpretation, interpret
from ...india_news.read import NewsView
from ...india_workspace import Positive
from ...ownership_views import Panel, Queue
from ...research_agent import Result, digest
from ...research_agent.india import IndiaCoordinator
from ...review_v2 import bindings


class SectorLead(Record):
    """Signed hundredths of one basis point against the sector over the same 15-minute interval."""

    symbol: ID
    hundredths_bp: int
    starting_paise: Positive
    round_trip_paise: Positive

    def render(self) -> str:
        magnitude = abs(self.hundredths_bp)
        if not magnitude:
            return f"{self.symbol} matched its sector over 15 minutes."
        verb, noun = ("led", "lead") if self.hundredths_bp > 0 else ("trailed", "lag")
        denominator = 10_000 * self.round_trip_paise
        percentage = (self.starting_paise * magnitude + denominator // 2) // denominator
        value = f"{magnitude // 100}.{magnitude % 100:02d}"
        return (
            f"{self.symbol} {verb} its sector by {value} basis points over 15 minutes. "
            f"That {noun} was about {percentage}% of estimated round-trip costs."
        )

    def verify(self, text: str):
        if text != self.render():
            raise ValueError("Changed direction, comparison, cost or unit")


class Correction(Record):
    prior_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    reviewer: ID
    recorded_ms: Stamp
    reason: str = Field(min_length=1, max_length=300)


class Note(Record):
    snapshot: Snapshot
    case: ID
    version: Stamp
    portfolio: ID
    result: Result
    filing: Interpretation
    guidance: Literal["missing", "incomparable", "contradiction", "consistent"]
    disposition: Literal["abstain", "review", "reject", "watch", "wait", "unchanged"]
    tools: tuple[ID, ...]
    queue: Queue | None
    panel_vector: str | None
    contrary: str | None
    prior_sha256: str | None
    correction: Correction | None
    expires_ms: Stamp
    allocation_paise: Literal[0] = 0

    @property
    def fingerprint(self):
        return digest(self.model_dump(mode="json"))


def _comparison(previous, latest):
    if not previous or not previous.amounts or not latest.amounts:
        return "missing"
    earlier = {row[:3]: row[3] for row in previous.amounts}
    now = {row[:3]: row[3] for row in latest.amounts}
    if earlier.keys() != now.keys():
        return "incomparable"
    return "consistent" if earlier == now else "contradiction"


def investigate(
    coordinator: IndiaCoordinator,
    view: NewsView,
    documents: tuple[Document, ...],
    *,
    current: Callable[[], NewsView],
    now_ms: int,
    previous: Document | None = None,
    ownership: Callable[[], Panel] | None = None,
    prior: Note | None = None,
    correction: Correction | None = None,
) -> Note:
    """One already completed investigation per horizon. A revision opens a new note."""
    if not isinstance(coordinator, IndiaCoordinator):
        raise PermissionError("India case required")
    task = coordinator.task
    snap = task.snapshot
    scope = snap.scope
    view = NewsView.model_validate(view)
    tools = tuple(r.tool for r in task.references)
    if (
        view.evidence.snapshot != snap
        or type(now_ms) is not int
        or not scope.cutoff_ms <= now_ms < task.deadline
        or tools != ("analyze_news",)
        or task.references[0].reference != snap.id
        or (scope.horizon == "ownership") != (ownership is not None)
    ):
        raise PermissionError("Unbound India investigation")
    result = coordinator.current()
    if not result or result.expires <= now_ms:
        raise PermissionError("Expired investigation")
    panel = Panel.model_validate(ownership()) if ownership else None
    if panel:
        case = panel.case
        if (
            not now_ms < case.snapshot.expires_ms <= min(snap.expires_ms, view.window.expires_ms)
            or case.snapshot != snap.model_copy(update={"expires_ms": case.snapshot.expires_ms})
            or (case.case_id, case.version, case.portfolio) != (task.case, task.version, task.portfolio)
            or panel.issuer != scope.subject
            or panel.queue != case.decision
            or bindings(case)[1] != panel.vector
            or case.claims != view.evidence.claims
            or case.coverage != view.evidence.coverage
        ):
            raise PermissionError("Foreign ownership panel")
    if prior is not None:
        prior = Note.model_validate(prior)
        old = prior.snapshot
        if (
            (
                old.profile,
                old.principal,
                old.scope.venue,
                old.scope.subject,
                old.scope.horizon,
                prior.portfolio,
                prior.case,
            )
            != (snap.profile, snap.principal, scope.venue, scope.subject, scope.horizon, task.portfolio, task.case)
            or prior.version >= task.version
            or old.scope.cutoff_ms > scope.cutoff_ms
            or old.position > snap.position
        ):
            raise PermissionError("Unrelated original assessment")
    if correction is not None:
        correction = Correction.model_validate(correction)
        if (
            prior is None
            or correction.prior_sha256 != prior.fingerprint
            or correction.reviewer != snap.principal
            or not prior.snapshot.scope.cutoff_ms <= correction.recorded_ms <= scope.cutoff_ms
        ):
            raise PermissionError("Unbound human correction")

    def read(rows):
        return interpret(view, rows, current=current, now_ms=now_ms)

    documents = tuple(Document.model_validate(d) for d in documents)
    previous = Document.model_validate(previous) if previous else None
    finding = read(documents)
    guidance = read((previous,)) if previous else None
    comparison = _comparison(guidance, finding)
    published = {(c.origin, c.id, c.version): c.published_ms for c in view.evidence.claims}
    if (
        previous
        and comparison != "missing"
        and any(
            published[previous.origin, previous.item, previous.version] >= published[d.origin, d.item, d.version]
            for d in documents
        )
    ):
        comparison = "incomparable"
    primary = any(d.kind in ("filing", "issuer", "regulator") for d in documents)
    if (
        not primary
        or finding.status in ("unavailable", "disputed")
        or previous is not None
        and (previous.kind not in ("filing", "issuer", "regulator") or comparison == "missing")
        or result.cause != "verified"
        or snap.id not in result.citations
        or result.decision in ("insufficient", "expired")
    ):
        status = "abstain"
    elif result.decision == "reject":
        status = "reject"
    elif (
        prior
        or comparison in ("contradiction", "incomparable")
        or result.decision == "investigate"
        or panel
        and (panel.urgent or panel.queue == "review-required")
    ):
        status = "review"
    elif result.decision == "wait":
        status = "wait"
    else:
        status = {"intraday": "watch", "swing": "wait", "ownership": "unchanged"}[scope.horizon]

    if coordinator.current() != result or current() != view or (ownership and ownership() != panel):
        raise PermissionError("Investigation changed")
    return Note(
        snapshot=snap,
        case=task.case,
        version=task.version,
        portfolio=task.portfolio,
        result=result,
        filing=finding,
        guidance=comparison,
        disposition=status,
        tools=tools,
        queue=panel.queue if panel else None,
        panel_vector=panel.vector if panel else None,
        contrary=panel.thesis.contrary if panel else None,
        prior_sha256=prior.fingerprint if prior else None,
        correction=correction,
        expires_ms=min(
            result.expires, view.window.expires_ms, panel.case.snapshot.expires_ms if panel else snap.expires_ms
        ),
    )


def three_horizons(notes: tuple[Note, ...]) -> tuple[Note, ...]:
    ordered = ("intraday", "swing", "ownership")
    by_horizon = {n.snapshot.scope.horizon: n for n in notes}
    if (
        len(notes) != 3
        or set(by_horizon) != set(ordered)
        or len({n.case for n in notes}) != 3
        or len(
            {
                (
                    n.snapshot.profile,
                    n.snapshot.principal,
                    n.snapshot.scope.subject,
                    n.snapshot.scope.venue,
                    n.portfolio,
                )
                for n in notes
            }
        )
        != 1
    ):
        raise ValueError("Independent scoped assessments required")
    return tuple(by_horizon[h] for h in ordered)
