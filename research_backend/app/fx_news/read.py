"""One dated, display-only FX view for the desk, saved cases and outcome review."""

from collections import defaultdict
from collections.abc import Callable
from typing import Literal

from pydantic import Field

from ..contracts_v2 import ID, Claim, Coverage, Evidence, Record, Snapshot, Stamp
from ..forex_workspace import currencies, orientation
from ..markets.contracts import digest
from .collect import Journal, Leg
from .identity import Event, Fact, History, history, surprise

Gate = Literal["clear", "unknown", "blocked"]


class Access(Record):
    snapshot: Snapshot
    enabled: bool
    model: bool = False
    reconciled: bool
    historical_sources: frozenset[ID]
    current_sources: frozenset[ID]
    native_base: Gate
    native_quote: Gate
    expires_ms: Stamp
    quote_digest: ID | None = None


class Tick(Record):
    at_ms: Stamp
    available_ms: Stamp
    committed: Stamp
    bid: int = Field(gt=0)
    ask: int = Field(gt=0)


class Quotes(Record):
    snapshot: Snapshot
    feed: ID
    digits: int = Field(ge=0, le=12)
    before: Tick
    after: Tick
    peer: ID
    comparison: Tick | None
    max_age_ms: Stamp


class Movement(Record):
    feed: ID
    digits: int
    bid_change: int
    ask_change: int
    spread_change: int
    peer: ID
    orientation: Literal["INVERSE", "POSITIVE"]
    peer_state: Literal["missing", "stale", "fresh"]


class Release(Record):
    event: Event
    state: Literal["known", "conflict", "withdrawn", "incomplete"]
    scheduled_ms: Stamp | None
    forecast: int | None
    forecast_at_release: int | None
    first_release_ms: Stamp | None
    first_actual: int | None
    latest_actual: int | None
    previous: int | None
    revised_previous: int | None
    surprise: int | None
    citations: tuple[ID, ...]


class LegView(Record):
    currency: ID
    coverage: tuple[Coverage, ...]
    releases: tuple[Release, ...]
    expected: tuple[Event, ...]
    delayed: tuple[Event, ...]
    gate: Gate


class PairView(Record):
    snapshot: Snapshot
    base: LegView
    quote: LegView
    gate: Gate
    evidence: Evidence
    movement: Movement | None
    attribution: Literal["unresolved"] = "unresolved"
    expires_ms: Stamp


def _claim(row: Fact, snap: Snapshot):
    return Claim(
        scope=snap.scope,
        id=row.item,
        source=row.source,
        origin=row.source,
        version=row.version,
        supersedes=row.previous if row.status != "reinstated" else None,
        status=row.status if row.status != "reinstated" else "original",
        citation=row.citation,
        title=f"{row.event.currency} {row.event.series} {row.kind}"[:300],
        published_ms=row.published_ms,
        received_ms=row.received_ms,
        available_ms=max(row.embargo_ms, row.published_ms, row.committed_by_ms),
        local_committed_by_ms=row.committed_by_ms,
        precision_ms=row.precision_ms,
        uncertainty_ms=row.uncertainty_ms,
        clock_domain=row.clock_domain,
        receipt_position=row.receipt_position,
        committed=row.committed,
    )


def _leg(leg: Leg, snapshot: Snapshot):
    items = defaultdict(list)
    for f in leg.facts:
        items[f.source, f.item].append(f)
    grouped = defaultdict(dict)
    states = {}
    for rows in items.values():
        path = history(tuple(rows), snapshot)
        for event, kind in {(r.event, r.kind) for r in rows}:
            if path.state != "known":
                states[event] = path.state
            if kind in grouped[event]:
                states[event] = "conflict"
            grouped[event][kind] = path
    releases = []
    claims = []
    for event, kinds in sorted(grouped.items(), key=lambda row: (row[0].series, row[0].period, row[0].unit)):
        state = states.get(event)
        if state:
            releases.append(
                Release(
                    event=event,
                    state=state,
                    scheduled_ms=None,
                    forecast=None,
                    first_release_ms=None,
                    first_actual=None,
                    latest_actual=None,
                    previous=None,
                    revised_previous=None,
                    surprise=None,
                    citations=(),
                    forecast_at_release=None,
                )
            )
            continue
        paths = [p for h in kinds.values() for p in h.chain if p.status != "retracted"]
        claims.extend(_claim(p, snapshot) for p in paths)
        actual = kinds.get("actual", History(state="conflict"))
        consensus = kinds.get("forecast", History(state="conflict"))
        values = {key: value.chain[-1].value for key, value in kinds.items()}
        first = actual.chain[0] if actual.chain else None
        delta = surprise(consensus, actual)
        releases.append(
            Release(
                event=event,
                state="known" if delta is not None else "incomplete",
                forecast_at_release=first.value - delta if delta is not None else None,
                scheduled_ms=values.get("schedule"),
                forecast=values.get("forecast"),
                first_release_ms=first.published_ms if first else None,
                first_actual=first.value if first else None,
                latest_actual=values.get("actual"),
                previous=values.get("previous"),
                revised_previous=values.get("revised_previous"),
                surprise=delta,
                citations=tuple(dict.fromkeys(p.citation for p in paths)),
            )
        )
    gate = "unknown" if states and leg.gate == "clear" else leg.gate
    return LegView(
        currency=leg.currency,
        coverage=leg.coverage,
        gate=gate,
        releases=tuple(releases),
        expected=leg.expected,
        delayed=leg.delayed,
    ), claims


def _movement(snap: Snapshot, quotes: Quotes, access: Access):
    q = Quotes.model_validate(quotes)
    if q.snapshot != snap or digest(q.model_dump(mode="json")) != access.quote_digest:
        raise PermissionError("Unverified quote window")
    cutoff = snap.scope.cutoff_ms
    for t in (q.before, q.after, q.comparison):
        if t and (t.ask < t.bid or not t.at_ms <= t.available_ms <= cutoff or not 0 < t.committed <= snap.position):
            raise ValueError("Unknown quote availability")
    if not q.before.at_ms < q.after.at_ms or cutoff - q.after.at_ms > q.max_age_ms:
        raise ValueError("Stale or unordered prices")
    bid, ask = q.after.bid - q.before.bid, q.after.ask - q.before.ask
    return Movement(
        feed=q.feed,
        digits=q.digits,
        bid_change=bid,
        ask_change=ask,
        spread_change=ask - bid,
        peer=q.peer,
        orientation=orientation(snap.scope.subject, q.peer),
        peer_state="missing"
        if not q.comparison
        else "stale"
        if cutoff - q.comparison.at_ms > q.max_age_ms
        else "fresh",
    )


def project(
    journal: Journal,
    snapshot: Snapshot,
    access: Callable[[Snapshot], Access | None],
    clock_ms: Callable[[], int],
    *,
    quotes: Quotes | None = None,
) -> PairView:
    """Resolve live rights twice. Never cache, fetch or fall back to another market."""
    snap = Snapshot.model_validate(snapshot)
    if snap.scope.venue != "FX" or snap.profile != journal.profile:
        raise PermissionError("Not a local FX cut")
    left, right = currencies(snap.scope.subject)

    def checked():
        result = access(snap)
        if result is None:
            raise PermissionError("Missing rights")
        grant = Access.model_validate(result)
        now = clock_ms()
        if (
            grant.snapshot != snap
            or not grant.enabled
            or not grant.reconciled
            or type(now) is not int
            or not snap.scope.cutoff_ms <= now < min(grant.expires_ms, snap.expires_ms)
        ):
            raise PermissionError("Stale display grant")
        return grant

    grant = checked()
    legs = (journal.leg(snap, left, grant.native_base), journal.leg(snap, right, grant.native_quote))
    sources = {c.source for leg in legs for c in leg.coverage if c.committed}
    if not sources <= grant.current_sources.intersection(grant.historical_sources):
        raise PermissionError("Revoked source")
    base, a = _leg(legs[0], snap)
    quote, b = _leg(legs[1], snap)
    gates = {base.gate, quote.gate}
    view = PairView(
        snapshot=snap,
        base=base,
        quote=quote,
        gate="blocked" if "blocked" in gates else "unknown" if "unknown" in gates else "clear",
        evidence=Evidence(snapshot=snap, coverage=base.coverage + quote.coverage, claims=tuple(a + b)),
        movement=_movement(snap, quotes, grant) if quotes else None,
        expires_ms=min(grant.expires_ms, snap.expires_ms),
    )
    if checked() != grant:
        raise PermissionError("Changed authority")
    return view
