"""Offline replay of independently sealed FX pages. No polling or dispatch."""

from collections import defaultdict
from collections.abc import Callable
from threading import Lock
from typing import Literal
from uuid import UUID

from pydantic import Field

from ..contracts_v2 import ID, Coverage, Epochs, Record, Snapshot, Stamp
from ..forex_workspace import currencies
from .identity import Event, Fact, Source, history, validate

CHANNELS = ("calendar", "official", "wire", "consensus")


class Lease(Record):
    profile: ID
    source: ID
    owner: UUID
    epochs: Epochs
    expires_ms: Stamp


class Page(Record):
    source: ID
    delivery: UUID
    scan: ID
    page: int = Field(ge=1, le=10000)
    expected: int = Field(ge=1, le=10000)
    start_ms: Stamp
    through_ms: Stamp
    committed: Stamp
    sealed_ms: Stamp
    state: Literal["verified", "delayed", "partial"]
    facts: tuple[Fact, ...]


class Leg(Record):
    expected: tuple[Event, ...]
    delayed: tuple[Event, ...]
    currency: ID
    coverage: tuple[Coverage, ...]
    facts: tuple[Fact, ...]
    gate: Literal["blocked", "unknown", "clear"]


class Journal:
    """Committed page proofs are supplied by an independent FX store, never allocated here."""

    def __init__(
        self,
        profile: str,
        sources: tuple[Source, ...],
        current: Callable[[str], Lease | None],
        sealed: Callable[[Lease, Page], bool],
        clock_ms: Callable[[], int],
    ):
        self.profile = profile
        self._sources = {s.id: Source.model_validate(s) for s in sources}
        if len(self._sources) != len(sources) or len({(s.currency, s.channel) for s in sources}) != len(sources):
            raise ValueError("Ambiguous currency source")
        self._current, self._sealed, self._clock = current, sealed, clock_ms
        self._lock = Lock()
        self._pages: dict[UUID, Page] = {}
        self._last: dict[str, Page] = {}

    def _check(self, lease, page):
        now = self._clock()
        live = self._current(page.source)
        if (
            not live
            or Lease.model_validate(live) != lease
            or lease.profile != self.profile
            or lease.source != page.source
            or type(now) is not int
            or not page.sealed_ms <= now < lease.expires_ms
        ):
            raise PermissionError("Stale intake")

    def observe(self, lease: Lease, page: Page) -> bool:
        lease = Lease.model_validate(lease)
        page = Page.model_validate(page)
        with self._lock:
            self._check(lease, page)
            source = self._sources.get(page.source)
            if not source or not (
                source.from_ms <= page.start_ms <= page.through_ms <= page.sealed_ms < source.until_ms
            ):
                raise ValueError("Invalid source window")
            if page.delivery in self._pages:
                if self._pages[page.delivery] != page:
                    raise ValueError("Conflicting delivery")
                return False
            previous = self._last.get(source.id)
            if (
                page.page > page.expected
                or not page.committed
                or (previous and (page.committed <= previous.committed or page.sealed_ms < previous.sealed_ms))
            ):
                raise ValueError("Invalid source watermark")
            if previous and previous.scan == page.scan:
                if (page.page, page.expected, page.start_ms, page.through_ms) != (
                    previous.page + 1,
                    previous.expected,
                    previous.start_ms,
                    previous.through_ms,
                ):
                    raise ValueError("Gap or changed scan")
            elif (
                page.page != 1
                or (
                    previous
                    and (
                        previous.page != previous.expected
                        or page.start_ms > previous.through_ms
                        or page.through_ms < previous.through_ms
                    )
                )
                or any(p.source == page.source and p.scan == page.scan for p in self._pages.values())
            ):
                raise ValueError("Unresolved source gap")
            for fact in page.facts:
                validate(source, fact)
                if fact.committed != page.committed or fact.committed_by_ms != page.sealed_ms:
                    raise ValueError("Fact is not part of this sealed commit")
            if self._sealed(lease, page) is not True:
                raise PermissionError("Not in the committed FX snapshot")
            self._check(lease, page)
            self._pages[page.delivery] = self._last[page.source] = page
            return True

    def leg(self, snapshot: Snapshot, currency: str, native_gate: str) -> Leg:
        cut = Snapshot.model_validate(snapshot)
        if (
            cut.profile != self.profile
            or cut.scope.venue != "FX"
            or currency not in currencies(cut.scope.subject)
            or native_gate not in ("blocked", "unknown", "clear")
        ):
            raise PermissionError("Wrong currency scope or gate")
        with self._lock:
            pages = tuple(self._pages.values())
        cutoff = cut.scope.cutoff_ms
        facts = []
        coverage = []
        for channel in CHANNELS:
            source = next((s for s in self._sources.values() if (s.currency, s.channel) == (currency, channel)), None)
            rows = [
                p
                for p in pages
                if source and p.source == source.id and p.committed <= cut.position and p.sealed_ms <= cutoff
            ]
            last = rows[-1] if rows else None
            state = "unknown"
            if last and source and source.from_ms <= cutoff < source.until_ms:
                facts.extend(f for p in rows for f in p.facts if f.eligible(cut))
                scan = [p for p in rows if p.scan == last.scan]
                if any(p.state == "delayed" for p in scan):
                    state = "delayed"
                elif last.expected != len(scan) or any(p.state != "verified" for p in scan):
                    state = "partial"
                elif last.through_ms != cutoff:
                    state = "stale"
                else:
                    state = "complete"
            coverage.append(
                Coverage(
                    source=source.id if source else currency + "." + channel,
                    state=state,
                    committed=last.committed if last else 0,
                    attempted_ms=last.through_ms if last else None,
                    attempted_from_ms=last.start_ms if last else None,
                    complete_from_ms=last.start_ms if state == "complete" else None,
                    complete_through_ms=cutoff if state == "complete" else None,
                    lag_ms=cutoff - last.through_ms if last else None,
                    missing=() if state == "complete" else (channel,),
                    affected=(currency,),
                )
            )
        grouped = defaultdict(list)
        for fact in facts:
            grouped[fact.source, fact.item].append(fact)
        heads = [history(tuple(group), cut) for group in grouped.values()]
        active = [h.chain[-1] for h in heads if h.state == "known"]
        due = tuple(dict.fromkeys(f.event for f in active if f.kind == "schedule" and f.value <= cutoff))
        arrived = {f.event for f in active if f.kind == "actual"}
        delayed = tuple(event for event in due if event not in arrived)
        complete = (
            not delayed and all(c.state == "complete" for c in coverage) and all(h.state == "known" for h in heads)
        )
        gate = native_gate if native_gate == "blocked" or complete else "unknown"
        return Leg(
            currency=currency, coverage=tuple(coverage), facts=tuple(facts), gate=gate, expected=due, delayed=delayed
        )
