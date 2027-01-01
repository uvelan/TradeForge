"""One scoped projection for the desk, saved review and model inputs. Display limits are applied last."""

from collections import defaultdict
from collections.abc import Callable
from typing import Literal

from ..contracts_v2 import ID, Claim, Evidence, Record, Snapshot, Stamp
from ..india_workspace import Listing, Session
from .collect import Batch, Grant
from .identity import DocumentKind, history, resolve


class Window(Record):
    kind: Literal["control24", "since-close", "catalyst", "thesis"]
    start_ms: Stamp
    expires_ms: Stamp


class Proof(Record):
    source: ID
    origin: ID
    item: ID
    version: ID
    citation: ID
    document_kind: DocumentKind
    content_sha256: str
    primary: bool


class NewsView(Record):
    evidence: Evidence
    window: Window
    general: tuple[Claim, ...]
    history: tuple[Claim, ...]
    unresolved: Stamp
    conflicts: Stamp
    retractions: Stamp
    archived: Stamp
    proofs: tuple[Proof, ...] = ()

    @property
    def display(self):
        return self.evidence.claims[:5]

    @property
    def omitted(self):
        return max(0, len(self.evidence.claims) - 5)


def _claim(n, link, snap):
    return Claim(
        id=n.item,
        origin=n.origin,
        source=n.source,
        scope=snap.scope,
        version=n.version,
        supersedes=n.predecessor,
        status="amended" if n.change == "reinstated" else n.change,
        citation=n.citation,
        title=n.title,
        published_ms=n.published_ms,
        received_ms=n.received_ms,
        available_ms=max(n.published_ms, n.parsed_ms, n.embargo_ms, link.known_ms),
        committed=max(n.committed, link.committed),
        receipt_position=n.receipt_position,
        clock_domain="UTC",
        local_committed_by_ms=n.committed_by_ms,
        precision_ms=n.precision_ms,
        uncertainty_ms=n.uncertainty_ms,
    )


def project(
    snap: Snapshot,
    batches: tuple[Batch, ...],
    listings: tuple[Listing, ...],
    window: Window,
    *,
    authority: Callable[[], tuple[Snapshot, tuple[Grant, ...], int]],
    purpose: Literal["display", "model"],
    calendar: tuple[Session, ...] = (),
) -> NewsView:
    """Authority returns the live snapshot, exact source grants and clock before and after projection."""
    if purpose not in ("model", "display"):
        raise PermissionError("Unsupported purpose")
    snap = Snapshot.model_validate(snap)
    window = Window.model_validate(window)
    batches = tuple(Batch.model_validate(b) for b in batches)
    listings = tuple(Listing.model_validate(r) for r in listings)
    calendar = tuple(Session.model_validate(r) for r in calendar)
    scope = snap.scope
    cutoff = scope.cutoff_ms
    if (
        scope.venue == "FX"
        or window.start_ms > cutoff
        or window.kind == "control24"
        and window.start_ms != max(0, cutoff - 86400000)
        or window.kind == "since-close"
        and window.start_ms
        != max((s.close_ms for s in calendar if s.visible(snap) and s.trading and s.close_ms < cutoff), default=None)
        or window.kind == "thesis"
        and scope.horizon != "ownership"
        or window.kind == "catalyst"
        and scope.horizon != "swing"
    ):
        raise ValueError("Unproven historical window")

    def authorize():
        current, grants, now = authority()
        if (
            current != snap
            or type(now) is not int
            or now >= window.expires_ms
            or len(grants) != len(batches)
            or len(set(grants)) != len(grants)
            or set(grants) != {b.request.grant for b in batches}
        ):
            raise PermissionError("Evidence changed")
        for batch in batches:
            batch.authorize_subject(snap)
            right = batch.request.grant
            if (
                (not right.allows(snap, now, purpose) and not (batch.coverage.state == "stopped" and not batch.records))
                or right.profile != snap.profile
                or right.venue != scope.venue
                or not cutoff <= now < snap.expires_ms
                or batch.request.lease != snap.epochs.owner
                or batch.coverage.source != right.source
                or batch.coverage.committed > snap.position
                or batch.request.grant.channel in ("quotes", "statements")
            ):
                raise PermissionError("No current news grant")

    authorize()
    # Bound every downstream use by the earliest grant for any participating source.
    deadlines = [b.request.grant.expires_ms for b in batches if b.coverage.state != "stopped"]
    window = window.model_copy(update={"expires_ms": min(window.expires_ms, snap.expires_ms, *deadlines)})
    groups = defaultdict(list)
    coverage = []
    archived = unresolved = conflicts = retractions = 0
    for batch in batches:
        row = batch.coverage
        if row.complete_from_ms is not None and row.complete_from_ms > window.start_ms:
            row = row.model_copy(
                update=dict(state="partial", missing=("window",), complete_from_ms=None, complete_through_ms=None)
            )
        coverage.append(row)
        for n in batch.records:
            if n.venue != scope.venue or n.source != row.source or n.archival != batch.request.archive:
                raise ValueError("Mismatched source")
            if not n.available(snap):
                continue
            if n.archival:
                archived += 1
                continue
            groups[n.origin, n.item].append(n)
    heads, general, versions, proofs = [], [], [], []
    grants = {b.request.grant.source: b.request.grant for b in batches}
    for key in sorted(groups):
        result = history(tuple(groups[key]), snap)
        relevant = False
        for n in result.versions:
            link = resolve(n, listings, snap)
            if link.state == "unresolved":
                unresolved += 1
                continue
            if link.state == "resolved" and link.issuer != scope.subject:
                continue
            if max(link.known_ms, n.committed_by_ms) + n.precision_ms - 1 + n.uncertainty_ms > cutoff:
                unresolved += 1
                continue
            relevant = True
            right = grants[n.source]
            if right.link_only and n.title != "Link only":
                raise PermissionError("Unredacted link")
            claim = _claim(n, link, snap)
            versions.append(claim)
            if result.head == n and claim.published_ms >= window.start_ms:
                (heads if link.state == "resolved" else general).append(claim)
                if link.state == "resolved" and n.document_kind and not right.link_only:
                    proofs.append(
                        Proof(
                            source=n.source,
                            origin=n.origin,
                            item=n.item,
                            version=n.version,
                            citation=n.citation,
                            document_kind=n.document_kind,
                            content_sha256=n.content_sha256,
                            primary=n.authoritative
                            and right.channel in ("NSE", "BSE", "issuer", "RBI-press", "RBI-notices"),
                        )
                    )
        conflicts += int(relevant and result.state == "conflict")
        retractions += int(relevant and result.state == "retracted")

    def ordered(rows):
        return tuple(sorted(rows, key=lambda c: (-c.published_ms, c.origin, c.id, c.version)))

    evidence = Evidence(snapshot=snap, coverage=tuple(sorted(coverage, key=lambda c: c.source)), claims=ordered(heads))
    result = NewsView(
        evidence=evidence,
        window=window,
        general=ordered(general),
        history=ordered(versions),
        unresolved=unresolved,
        conflicts=conflicts,
        retractions=retractions,
        archived=archived,
        proofs=tuple(proofs),
    )
    authorize()
    return result
