"""Profile-local reader over immutable, already committed evidence cuts.

The local principal and authoritative grants are injected by the profile. No
request parameter selects a grant, storage location, market or remote reader.
"""

import hmac
import secrets
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Literal

from fastapi import Request
from pydantic import model_validator

from .contracts_v2 import ID, Case, CaseKey, Claim, Evidence, Expired, Market, Page, Record, Scope, Snapshot, reject


class Grant(Record):
    """The whole projection must be displayable both at cutoff and at read time."""

    snapshot: Snapshot
    reconciled: bool
    enabled: bool
    operations: tuple[Literal["coverage", "events", "event", "case"], ...]
    historical_sources: tuple[ID, ...]
    current_sources: tuple[ID, ...]
    cases: tuple[CaseKey, ...] = ()


def _key(case: Case) -> CaseKey:
    return CaseKey(**{name: getattr(case, name) for name in CaseKey.model_fields})


class Publication(Record):
    """A complete cut before pagination. Incomplete ingestion is described by coverage."""

    grant: Grant
    evidence: Evidence
    cases: tuple[Case, ...] = ()

    @model_validator(mode="after")
    def bound(self):
        if self.evidence.snapshot != self.grant.snapshot or self.evidence.omissions:
            raise ValueError("Expected the complete authorised cut")
        if len({_key(case) for case in self.cases}) != len(self.cases):
            raise ValueError("Ambiguous case version")
        sources = {row.source for row in self.evidence.coverage}
        versions = set(self.evidence.claims)
        coverage = set(self.evidence.coverage)
        for case in self.cases:
            if case.snapshot != self.grant.snapshot or _key(case) not in self.grant.cases:
                raise ValueError("Unbound case")
            if not versions.issuperset(case.claims):
                raise ValueError("Case evidence absent from the authorised cut")
            if not coverage.issuperset(case.coverage):
                raise ValueError("Case coverage absent from the authorised cut")
        if not sources <= set(self.grant.current_sources).intersection(self.grant.historical_sources):
            raise ValueError("Missing display rights")
        return self


def _head(rows: list[Claim]) -> Claim:
    """Use explicit lineage, never the arrival order of original and correction."""
    versions = {row.version for row in rows}
    parents = {row.supersedes for row in rows if row.supersedes is not None}
    tips = [row for row in rows if row.version not in parents]
    retractions = [row for row in rows if row.status == "retracted"]
    if len(retractions) == 1:
        # This contract has no reinstatement operation. Even a late original
        # cannot clear a verified tombstone.
        return retractions[0]
    if not retractions and len(tips) == 1 and parents <= versions and all(row.status != "conflict" for row in rows):
        return tips[0]
    # Surface the conflict without choosing one of its disputed titles.
    return max(rows, key=lambda c: (c.committed, c.version)).model_copy(
        update={"status": "conflict", "title": "Unresolved versions"}
    )


def current_case(case: Case, evidence: Evidence) -> bool:
    """Never allow a superseded, withdrawn or disputed basis to act as current."""
    groups = defaultdict(list)
    for claim in evidence.claims:
        groups[claim.origin, claim.id].append(claim)
    for claim in case.claims:
        rows = groups.get((claim.origin, claim.id))
        if not rows or claim.status in ("retracted", "conflict") or _head(rows) != claim:
            return False
    return True


class LocalReader:
    """A bounded immutable publication set, with live local checks on every use.

    A new profile instance or publication gets a new cursor key. The authority
    must never roll epochs back, including after a restore or a stop.
    """

    def __init__(
        self,
        market: Market,
        profile: str,
        publications: Iterable[Publication],
        principal: Callable[[Request], str | None],
        current: Callable[[str, Scope], Grant | None],
        *,
        clock_ms: Callable[[], int],
    ):
        if market not in ("INDIA", "FX") or not profile:
            raise ValueError("Missing market profile")
        self._clock = clock_ms
        self._principal = principal
        self._current = current
        self._secret = secrets.token_bytes(32)
        self._cuts: dict[Snapshot, Publication] = {}
        for value in publications:
            cut = Publication.model_validate(value)
            snap = cut.grant.snapshot
            if snap.profile != profile or (snap.scope.venue == "FX") != (market == "FX") or snap in self._cuts:
                raise ValueError("Wrong or duplicate profile snapshot")
            self._cuts[snap] = cut

    def _grant(self, request: Request, scope: Scope) -> Grant:
        user = self._principal(request)
        if not user:
            reject("denied")
        raw = self._current(user, scope)
        if raw is None:
            reject("denied")
        grant = Grant.model_validate(raw)
        snap = grant.snapshot
        if snap.principal != user or snap.scope != scope or not grant.enabled or not grant.reconciled:
            reject("denied")
        if snap not in self._cuts or self._cuts[snap].grant != grant:
            reject("stale")
        now = self._clock()
        if type(now) is not int or not snap.scope.cutoff_ms <= now < 2**63:
            reject("unavailable")
        if now >= snap.expires_ms:
            raise Expired()
        return grant

    def _cursor(self, snap: Snapshot, limit: int, offset: int) -> str:
        message = f"{snap.model_dump_json()}:{limit}:{offset}".encode()
        return f"c{offset}." + hmac.digest(self._secret, message, "sha256").hex()

    def _offset(self, snap: Snapshot, kind: str, limit: int, cursor: str | None) -> int:
        if cursor is None:
            return 0
        prefix = cursor.partition(".")[0]
        if kind != "events" or not prefix.startswith("c") or not prefix[1:].isdigit():
            reject("stale")
        offset = int(prefix[1:])
        if offset <= 0 or not hmac.compare_digest(cursor, self._cursor(snap, limit, offset)):
            reject("stale")
        return offset

    def authorize(self, request, scope, kind, identity, cursor, limit) -> Snapshot:
        grant = self._grant(request, scope)
        if kind not in grant.operations or (kind == "case" and identity not in grant.cases):
            reject("denied")
        self._offset(grant.snapshot, kind, limit, cursor)
        return grant.snapshot

    def valid(self, request: Request, snapshot: Snapshot) -> bool:
        return self._grant(request, snapshot.scope).snapshot == snapshot

    def read(self, request, snapshot, kind, identity, cursor, limit) -> Page | Case:
        if self.authorize(request, snapshot.scope, kind, identity, cursor, limit) != snapshot:
            reject("stale")
        cut = self._cuts[snapshot]
        evidence = cut.evidence
        if kind == "coverage":
            return Page(snapshot=snapshot, coverage=evidence.coverage, claims=())
        if kind == "case":
            for case in cut.cases:
                if _key(case) == identity:
                    if not current_case(case, evidence):
                        reject("stale")
                    return case
            reject("missing")
        groups = defaultdict(list)
        for claim in evidence.claims:
            if kind != "event" or claim.id == identity:
                groups[claim.origin, claim.id].append(claim)
        if kind == "event":
            history = []
            for rows in groups.values():
                conflict = _head(rows).status == "conflict"
                for row in rows:
                    history.append(row.model_copy(update={"status": "conflict"}) if conflict else row)
            return Page(snapshot=snapshot, coverage=evidence.coverage, claims=tuple(history))
        heads = sorted(
            (_head(rows) for rows in groups.values()),
            key=lambda c: (-c.latest_ms, -c.committed, c.origin, c.id),
        )
        start = self._offset(snapshot, kind, limit, cursor)
        end = start + limit
        return Page(
            snapshot=snapshot,
            coverage=evidence.coverage,
            claims=tuple(heads[start:end]),
            omissions=max(0, len(heads) - end),
            next_cursor=self._cursor(snapshot, limit, end) if end < len(heads) else None,
        )
