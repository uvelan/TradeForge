"""Build news reads from one committed local PostgreSQL profile. Never mount a route.

The publisher is a trusted internal caller. The web reader gets a frozen cut
and a revocation check, never the connection or the incoming provider pages.
"""

from collections import defaultdict
from pathlib import Path
from typing import Literal

from psycopg.pq import TransactionStatus
from pydantic import Field, field_validator

from tradeforge.storage_profiles import Profile

from .contracts_v2 import ID, Claim, Coverage, Evidence, Record, Stamp
from .evidence_reader_v2 import Grant, LocalReader, Publication


class Notice(Record):
    """One reviewed upstream assertion. None is unresolved, never market-wide."""

    subject: ID | None
    origin: ID
    id: ID
    version: ID
    supersedes: ID | None
    status: Literal["original", "amended", "retracted", "conflict"]
    title: str = Field(min_length=1, max_length=300)
    citation: ID
    published_ms: Stamp
    available_ms: Stamp
    clock_domain: Literal["UTC"]
    precision_ms: Stamp = Field(ge=1)
    uncertainty_ms: Stamp

    @field_validator("subject", mode="before")
    @classmethod
    def unresolved_identity(cls, value):
        if isinstance(value, str) and (not value.strip() or value.strip() == "*"):
            return None
        return value


class NewsPage(Record):
    format: Literal["news.v1"]
    notices: tuple[Notice, ...]


def _sources(profile: Profile, grant: Grant):
    snap = grant.snapshot
    if (
        not grant.enabled
        or not grant.reconciled
        or not grant.current_sources
        or snap.profile != str(profile.profile)
        or (snap.scope.venue == "FX") != (profile.market == "FX")
        or snap.epochs.rights == 0
        or snap.epochs.owner == 0
        or set(grant.current_sources) != set(grant.historical_sources)
        or len(set(grant.current_sources)) != len(grant.current_sources)
        or grant.cases
        or "case" in grant.operations
    ):
        raise PermissionError("Not an active local news grant")
    return sorted(grant.current_sources)


def _project(grant, rows, sealed_ms):
    """Filter the complete authorised population before revision grouping or pagination."""
    snap = grant.snapshot
    scope = snap.scope
    if type(sealed_ms) is not int or not 0 < sealed_ms <= scope.cutoff_ms:
        raise ValueError("Missing committed cutoff proof")
    claims = {}
    seen = defaultdict(list)
    unresolved = set()
    heads = defaultdict(set)
    for source, position, received, start, end, payload in rows:
        if (
            source not in grant.current_sources
            or not 0 < position <= snap.position
            or not 0 <= start < end <= received <= sealed_ms
        ):
            raise ValueError("Invalid committed observation")
        page = NewsPage.model_validate_json(payload)
        seen[source].append((position, start, end))
        for item in page.notices:
            if item.available_ms < max(received, item.published_ms):
                raise ValueError("Unproven notice availability")
            if item.available_ms + item.precision_ms - 1 + item.uncertainty_ms > scope.cutoff_ms:
                continue
            if item.subject is None:
                unresolved.add(source)
            heads[item.origin, item.id].add(item.subject)
            if item.subject != scope.subject:
                continue
            key = (item.origin, item.id, item.version)
            fact = Claim(
                scope=scope,
                source=source,
                received_ms=received,
                committed=position,
                # This intake persists receipt and projection in one atomic page.
                receipt_position=position,
                local_committed_by_ms=sealed_ms,
                **item.model_dump(exclude={"subject"}),
            )
            # Preserve first committed visibility. Re-delivery never rewrites
            # an earlier clock, citation or title, including across sources.
            if key in claims:
                previous = claims[key]
                if previous.model_dump(
                    exclude={"source", "received_ms", "receipt_position", "committed", "available_ms"}
                ) != fact.model_dump(
                    exclude={"source", "received_ms", "receipt_position", "committed", "available_ms"}
                ):
                    raise ValueError("Disputed revision")
                if previous.committed <= position:
                    continue
            claims[key] = fact
    if any(scope.subject in names and len(names) > 1 for names in heads.values()):
        raise ValueError("Reconcile changed subjects before publication")
    coverage = []
    for source in sorted(grant.current_sources):
        # Successful pages alone cannot certify an interval, including an empty one.
        pages = seen[source]
        position, start, end = max(pages, default=(snap.position, None, None))
        state = "unresolved" if source in unresolved else ("partial" if pages else "unknown")
        coverage.append(
            Coverage(
                source=source,
                state=state,
                committed=position,
                attempted_from_ms=start,
                attempted_ms=end,
                complete_through_ms=None,
                lag_ms=None,
                missing=(),
                affected=(scope.subject,),
            )
        )
    return Publication(
        grant=grant, evidence=Evidence(snapshot=snap, coverage=tuple(coverage), claims=tuple(claims.values()))
    )


def _read(conn, profile, grant, *, include_pages):
    sources = _sources(profile, grant)
    snap = grant.snapshot
    # Reject a caller's old repeatable-read snapshot and uncommitted writes.
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise PermissionError("A fresh committed read is required")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        instance = conn.execute("SELECT * FROM tf_evidence.publisher_instance()").fetchone()
        if (
            not instance
            or instance[0] != profile.cluster
            or instance[1] // 10000 != 16
            or Path(instance[2]).resolve() != profile.data
        ):
            raise PermissionError("Wrong publication cluster")
        current = conn.execute("""
            SELECT profile,market,generation,rights,position,sealed_ms FROM tf_evidence.publication_head
        """).fetchone()
        if (
            not current
            or current[:5] != (profile.profile, profile.market, snap.epochs.owner, snap.epochs.rights, snap.position)
            or len(current) != 6
            or type(current[5]) is not int
            or not 0 < current[5] <= snap.scope.cutoff_ms
        ):
            raise PermissionError("Stale publication authority")
        params = (snap.scope.venue, sources, snap.scope.cutoff_ms, snap.position)
        if conn.execute("SELECT tf_evidence.publication_valid(%s,%s::text[],%s::bigint)", params[:3]).fetchone() != (
            True,
        ):
            raise PermissionError("Reconciliation required")
        # A page can disappear or be redacted without moving the high water
        # mark. Verify both the original content and its provenance on reuse.
        witness = tuple(
            conn.execute(
                """
            SELECT pg_catalog.sha256(pg_catalog.convert_to(to_jsonb(p)::text,'UTF8'))
            FROM tf_evidence.publication_pages p
            WHERE venue=%s AND source=ANY(%s) AND observed_ms<=%s AND position<=%s
            ORDER BY position
        """,
                params,
            )
        )
        if any(value is None for (value,) in witness):
            raise PermissionError("Reconciliation required")
        if include_pages:
            rows = conn.execute(
                """
                SELECT source,position,observed_ms,interval_start,interval_end,payload::text
                FROM tf_evidence.publication_pages
                WHERE venue=%s AND source=ANY(%s) AND observed_ms<=%s AND position<=%s
                ORDER BY position
            """,
                params,
            )
            return _project(grant, rows, current[5]), (current[5], witness)
        return current[5], witness


def committed_reader(profile: Profile, connect, grant: Grant, principal, current, *, clock_ms):
    """One grant per cut. Both local authority and committed head must still match on every use."""
    grant = Grant.model_validate(grant)
    snap = grant.snapshot
    _sources(profile, grant)
    now = clock_ms()
    if type(now) is not int or not snap.scope.cutoff_ms <= now < snap.expires_ms:
        raise PermissionError("Outside publication interval")
    if current(snap.principal, snap.scope) != grant:
        raise PermissionError("No publication grant")
    with connect() as conn:
        cut, witness = _read(conn, profile, grant, include_pages=True)

    def live(user, scope):
        if user != snap.principal or scope != snap.scope or current(user, scope) != grant:
            return None
        with connect() as conn:
            if _read(conn, profile, grant, include_pages=False) != witness:
                raise PermissionError("Publication evidence changed")
        return grant if current(user, scope) == grant else None

    if not live(snap.principal, snap.scope):
        raise PermissionError("Publication grant changed")
    return LocalReader(profile.market, str(profile.profile), (cut,), principal, live, clock_ms=clock_ms)
