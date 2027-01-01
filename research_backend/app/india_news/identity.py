"""Immutable source revisions and dated Indian listing links. No ticker wildcard fallback."""

from typing import Literal

from pydantic import Field, model_validator

from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..india_workspace import Listing, Positive, Venue

DocumentKind = Literal["filing", "issuer", "regulator", "transcript", "news"]


class Notice(Record):
    source: ID
    origin: ID
    item: ID
    version: ID
    predecessor: ID | None
    change: Literal["original", "amended", "retracted", "reinstated"]
    authoritative: bool
    document_kind: DocumentKind | None = None
    kind: Literal["issuer", "general"]
    venue: Venue
    exchange_id: ID | None = None
    isin: ID | None = None
    symbol: ID | None = None
    series: ID | None = None
    citation: ID
    title: str = Field(min_length=1, max_length=300)
    content_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    published_ms: Stamp | None
    received_ms: Stamp
    parsed_ms: Stamp
    embargo_ms: Stamp
    committed_by_ms: Stamp
    receipt_position: Positive
    committed: Positive
    precision_ms: Positive
    uncertainty_ms: Stamp
    archival: bool

    @model_validator(mode="after")
    def valid(self):
        if not (self.received_ms <= self.parsed_ms <= self.committed_by_ms and self.receipt_position <= self.committed):
            raise ValueError("Unordered local observations")
        if (
            self.predecessor == self.version
            or (self.change == "original" and self.predecessor)
            or (self.change in ("amended", "reinstated") and not self.predecessor)
        ):
            raise ValueError("Unverified lineage")
        if self.kind == "general" and any((self.exchange_id, self.isin, self.symbol, self.series)):
            raise ValueError("Conflicting event scope")
        return self

    def available(self, snap: Snapshot):
        return (
            self.published_ms is not None
            and self.committed <= snap.position
            and max(self.published_ms, self.parsed_ms, self.embargo_ms, self.committed_by_ms)
            + self.precision_ms
            - 1
            + self.uncertainty_ms
            <= snap.scope.cutoff_ms
        )


class Link(Record):
    state: Literal["resolved", "general", "unresolved"]
    issuer: ID | None = None
    known_ms: Stamp = 0
    committed: Stamp = 0


def resolve(notice: Notice, listings: tuple[Listing, ...], snap: Snapshot) -> Link:
    unknown = Link(state="unresolved")
    if snap.scope.venue == "FX" or not notice.available(snap):
        return unknown
    if notice.kind == "general":
        return Link(state="general") if notice.authoritative and notice.venue == snap.scope.venue else unknown
    if not (notice.exchange_id or notice.isin or notice.symbol):
        return unknown
    rows = [r for r in listings if r.known_ms <= snap.scope.cutoff_ms and r.committed <= snap.position]
    matches = [
        r
        for r in rows
        if r.venue == notice.venue
        and r.valid_at(notice.published_ms)
        and all(getattr(notice, key) in (None, getattr(r, key)) for key in ("exchange_id", "isin", "symbol", "series"))
    ]
    if len(matches) != 1 or matches[0].status != "active":
        return unknown
    source = matches[0]
    targets = [
        r
        for r in rows
        if r.issuer == source.issuer and r.venue == snap.scope.venue and r.valid_at(snap.scope.cutoff_ms)
    ]
    if len(targets) != 1 or targets[0].status != "active":
        return unknown
    target = targets[0]
    return Link(
        state="resolved",
        issuer=source.issuer,
        known_ms=max(source.known_ms, target.known_ms),
        committed=max(source.committed, target.committed),
    )


class History(Record):
    state: Literal["current", "conflict", "retracted", "absent"]
    versions: tuple[Notice, ...]
    head: Notice | None = None


def history(records: tuple[Notice, ...], snap: Snapshot) -> History:
    """One origin and item. A cache refresh or syndicated copy is never a successor."""
    eligible = [n for n in records if n.available(snap)]
    if len({(n.origin, n.item) for n in eligible}) > 1:
        raise ValueError("Mixed histories")
    by_id = {}
    disputed = False
    for n in sorted(eligible, key=lambda r: (r.receipt_position, r.committed, r.source, r.citation)):
        first = by_id.setdefault(n.version, n)
        if any(
            getattr(first, k) != getattr(n, k)
            for k in (
                "content_sha256",
                "document_kind",
                "predecessor",
                "change",
                "published_ms",
                "kind",
                "venue",
                "exchange_id",
                "isin",
                "symbol",
                "series",
                "title",
            )
        ):
            disputed = True
    versions = tuple(by_id.values())
    if not versions:
        return History(state="absent", versions=())
    conflict = History(state="conflict", versions=versions)
    if disputed or any(n.change != "original" and not n.authoritative for n in versions):
        return conflict
    tombs = {n.version for n in versions if n.change == "retracted"}
    restored = {n.predecessor for n in versions if n.change == "reinstated"}
    if tombs - restored:
        return History(state="retracted", versions=versions)
    if not restored <= tombs:
        return conflict
    tips = set(by_id) - {n.predecessor for n in versions}
    if len(tips) != 1:
        return conflict
    tip = by_id[tips.pop()]
    seen = set()
    node = tip
    while node is not None:
        if node.version in seen or (node.predecessor and node.predecessor not in by_id):
            return conflict
        seen.add(node.version)
        node = by_id.get(node.predecessor)
    if len(seen) != len(versions):
        return conflict
    return History(state="current", head=tip, versions=versions)
