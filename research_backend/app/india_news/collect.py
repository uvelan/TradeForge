"""Process one archived source request at a time. No provider client or dispatch path."""

from typing import Literal

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Coverage, Record, Snapshot, Stamp
from ..india_workspace import Positive, Venue
from .identity import Notice

Channel = Literal["NSE", "BSE", "RBI-press", "RBI-notices", "issuer", "Upstox", "quotes", "statements"]


class Grant(Record):
    profile: ID
    venue: Venue
    source: ID
    channel: Channel
    epoch: Positive
    expires_ms: Positive
    fetch: bool
    cache: bool
    display: bool
    model: bool
    link_only: bool
    enabled: bool

    def allows(self, snap: Snapshot, now_ms: int, purpose: str):
        return (
            self.enabled
            and type(now_ms) is int
            and snap.scope.cutoff_ms <= now_ms < min(self.expires_ms, snap.expires_ms)
            and self.profile == snap.profile
            and self.venue == snap.scope.venue
            and self.epoch == snap.epochs.rights
            and self.cache
            and self.display
            and (purpose == "display" or purpose == "model" and self.model and not self.link_only)
        )


class Request(Record):
    id: ID
    grant: Grant
    lease: Positive
    start_ms: Stamp
    end_ms: Stamp
    keys: tuple[ID, ...] = Field(min_length=1)
    archive: bool

    @model_validator(mode="after")
    def scope(self):
        if self.start_ms > self.end_ms or len(self.keys) != len(set(self.keys)):
            raise ValueError("Ambiguous interval")
        if self.grant.channel in ("NSE", "BSE") and self.grant.channel != self.grant.venue:
            raise ValueError("Incorrect venue")
        if self.grant.channel == "Upstox" and (
            len(self.keys) > 30 or not self.archive and self.end_ms - self.start_ms > 7 * 86400000
        ):
            raise ValueError("Outside live discovery bounds")
        return self


class Page(Record):
    request: ID
    delivery: ID
    lease: Positive
    position: Positive
    index: Positive
    count: Positive | None = Field(le=10000)
    total: Stamp | None
    covered: tuple[ID, ...]
    records: tuple[Notice, ...]


class Batch(Record):
    request: Request
    coverage: Coverage
    deliveries: tuple[ID, ...]
    records: tuple[Notice, ...]

    def authorize_subject(self, snap):
        # Keys at this boundary are canonical issuer IDs resolved at the frozen identity epoch.
        if (
            self.request.grant.channel in ("issuer", "Upstox", "statements", "quotes")
            and snap.scope.subject not in self.request.keys
        ):
            raise ValueError("No target key in source interval")


def collect(
    request: Request,
    pages: tuple[Page, ...],
    snap: Snapshot,
    *,
    now_ms: int,
    failure: Literal["delayed", "failed"] | None = None,
) -> Batch:
    """Fold the durable delivery log. A crash before a receipt leaves a gap until replay."""
    request = Request.model_validate(request)
    right = request.grant
    if (
        request.end_ms > snap.scope.cutoff_ms
        or right.venue != snap.scope.venue
        or request.lease != snap.epochs.owner
        or right.profile != snap.profile
    ):
        raise ValueError("Stale collection scope")
    denied = not (right.fetch and right.allows(snap, now_ms, "display"))
    deliveries, accepted = {}, {}
    gaps = set()
    for raw in () if denied else pages:
        page = Page.model_validate(raw)
        if page.request != request.id or page.lease != request.lease or page.position > snap.position:
            raise ValueError("Uncommitted or fenced delivery")
        if page.delivery in deliveries:
            if deliveries[page.delivery] != page:
                raise ValueError("Conflicting retry")
            continue
        if not set(page.covered) <= set(request.keys) or len(set(page.covered)) != len(page.covered):
            raise ValueError("Unrequested evidence")
        for n in page.records:
            if (
                n.venue != right.venue
                or n.source != right.source
                or n.archival != request.archive
                or n.committed > page.position
                or n.committed_by_ms > snap.scope.cutoff_ms
            ):
                raise ValueError("Foreign or late receipt")
        deliveries[page.delivery] = page
        if page.index in accepted:
            gaps.add("repeat-page")
        else:
            accepted[page.index] = page
    records = tuple(n for _, p in sorted(accepted.items()) for n in p.records)
    if len({(n.origin, n.item, n.version) for n in records}) != len(records):
        gaps.add("repeated-record")
    if right.link_only:
        records = tuple(n.model_copy(update={"title": "Link only"}) for n in records)
    if failure:
        gaps.add(failure)
    missing = set(request.keys) - {k for p in accepted.values() for k in p.covered}
    if missing:
        gaps.add("missing-key")
    if any(n.published_ms is None for n in records):
        gaps.add("unknown-time")
    counts = {(p.count, p.total) for p in accepted.values()}
    if len(counts) != 1:
        gaps.add("unproven-total")
    else:
        count, total = counts.pop()
        if count is None or count > 10000 or total != len(records) or sorted(accepted) != list(range(1, count + 1)):
            gaps.add("unproven-pages")
    if request.end_ms != snap.scope.cutoff_ms:
        gaps.add("lag")
    if denied:
        state = "stopped"
        gaps = {"denied"}
    elif request.archive:
        state = "archive_only"
    elif gaps:
        state = "delayed" if failure == "delayed" else "partial"
    else:
        state = "complete" if records else "verified_empty"
    proven = state in ("complete", "verified_empty")
    coverage = Coverage(
        source=right.source,
        committed=snap.position,
        state=state,
        attempted_from_ms=request.start_ms,
        attempted_ms=request.end_ms,
        lag_ms=snap.scope.cutoff_ms - request.end_ms,
        complete_from_ms=request.start_ms if proven else None,
        complete_through_ms=request.end_ms if proven else None,
        missing=tuple(sorted(gaps)),
        affected=tuple(sorted(missing)),
    )
    batch = Batch(request=request, coverage=coverage, deliveries=tuple(sorted(deliveries)), records=records)
    batch.authorize_subject(snap)
    return batch
