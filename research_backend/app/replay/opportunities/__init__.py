"""Offline FX_GAP_V1 observation grid. The caller supplies a frozen session and source stream."""

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from typing import Literal

MINUTE = 60_000
SCHEMA = "FX_GAP_V1/M1/coverage-1"
type OHLC = tuple[int, int, int, int]  # open, high, low, close, in integer points


def _encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True)
class Grid:
    session: str
    instruments: tuple[str, ...]
    first_close_ms: int
    last_close_ms: int
    calendar: str
    mapping: str
    generation: str
    clock: str
    feature: str
    permission: str
    required_peers: tuple[str, ...] = ()
    closures: tuple[int, ...] = ()
    delay_ms: int = 2_000
    tick: int = 1


@dataclass(frozen=True)
class Bar:
    instrument: str
    close_ms: int
    published_ms: int
    sequence: int
    bid: OHLC
    ask: OHLC
    closed: bool = True
    correction: str = ""


@dataclass(frozen=True)
class Quote:
    instrument: str
    observed_ms: int
    received_ms: int
    published_ms: int
    sequence: int
    bid: int
    ask: int
    peers: tuple[tuple[str, str], ...] = ()  # peer identity and version of its published inputs


@dataclass(frozen=True)
class Parent:
    formation_id: str
    instrument: str
    close_ms: int
    side: Literal["BUY", "SELL"]
    low: int
    high: int
    away: bool
    snapshot_digest: str


@dataclass(frozen=True)
class Observation:
    instrument: str
    close_ms: int
    cutoff_ms: int
    cursor: int
    status: Literal["CLOSED", "MISSING", "WARMUP", "INVALID", "UNAVAILABLE", "NO_SIGNAL", "DETECTED"]
    parent: Parent | None = None


@dataclass(frozen=True)
class Coverage:
    grid: Grid
    bars: tuple[Bar, ...]
    quotes: tuple[Quote, ...]
    observations: tuple[Observation, ...]

    @property
    def parents(self) -> tuple[Parent, ...]:
        return tuple(row.parent for row in self.observations if row.parent is not None)

    @property
    def expected(self) -> int:
        return sum(row.status != "CLOSED" for row in self.observations)

    @property
    def assessed(self) -> int:
        return sum(row.status in ("DETECTED", "NO_SIGNAL") for row in self.observations)

    def export(self) -> bytes:
        return _encode(dict(schema=SCHEMA, expected=self.expected, assessed=self.assessed, **asdict(self)))


def _prices(values: tuple[int, ...], tick: int) -> bool:
    return all(type(x) is int and 0 < x <= 10**12 and x % tick == 0 for x in values)


def _valid(bar: Bar, tick: int) -> bool:
    for prices in (bar.bid, bar.ask):
        if len(prices) != 4 or not _prices(prices, tick):
            return False
        start, high, low, end = prices
        if not (low <= start <= high and low <= end <= high):
            return False
    return (
        bar.closed is True
        and bar.published_ms >= bar.close_ms
        and all(b <= a for b, a in zip(bar.bid, bar.ask, strict=True))
    )


def _formation(grid: Grid, row: Observation, bars: tuple[Bar, ...], quote: Quote) -> Parent | None:
    # Same strict bid-wick bounds and separate away flag as paper_cycle._gap_setup.
    first, _, last = (b.bid for b in bars)
    side: Literal["BUY", "SELL"]
    if first[1] < last[2]:
        side, low, high, away = "BUY", first[1], last[2], last[3] > last[2]
    elif first[2] > last[1]:
        side, low, high, away = "SELL", last[1], first[2], last[3] < last[1]
    else:
        return None
    identity = ("FX", grid.session, row.instrument, "FX_GAP_V1", "M1", row.close_ms, side, [b.bid for b in bars])
    formation_id = sha256(_encode(identity)).hexdigest()
    snapshot = (SCHEMA, formation_id, asdict(grid), row.cutoff_ms, row.cursor, [asdict(b) for b in bars], asdict(quote))
    return Parent(
        formation_id, row.instrument, row.close_ms, side, low, high, away, sha256(_encode(snapshot)).hexdigest()
    )


def _assess(
    grid: Grid, instrument: str, close: int, cursor: int, history: dict[tuple[str, int], Bar], quote: Quote | None
) -> Observation:

    row = Observation(instrument, close, close + grid.delay_ms, cursor, "MISSING")
    if close in grid.closures:
        return replace(row, status="CLOSED")
    if (instrument, close) not in history:
        return row
    times = (close - 2 * MINUTE, close - MINUTE, close)
    if any(t in grid.closures or (instrument, t) not in history for t in times):
        return replace(row, status="WARMUP")
    bars = tuple(history[instrument, t] for t in times)
    if not all(_valid(b, grid.tick) for b in bars):
        return replace(row, status="INVALID")
    if quote is not None and (type(quote.observed_ms) is not int or type(quote.received_ms) is not int):
        return replace(row, status="INVALID")
    if quote is None or quote.observed_ms < max(close, row.cutoff_ms - 10_000):
        return replace(row, status="MISSING")
    if (
        not quote.observed_ms <= quote.received_ms <= quote.published_ms
        or not _prices((quote.bid, quote.ask), grid.tick)
        or quote.bid > quote.ask
    ):
        return replace(row, status="INVALID")
    peers = dict(quote.peers)
    if len(peers) != len(quote.peers) or not all(peers.get(peer) for peer in grid.required_peers):
        return replace(row, status="UNAVAILABLE")
    parent = _formation(grid, row, bars, quote)
    return replace(row, status="DETECTED" if parent else "NO_SIGNAL", parent=parent)


def detect(grid: Grid, bars: Iterable[Bar], quotes: Iterable[Quote]) -> Coverage:
    """Assess each boundary after all publications through its inclusive cutoff, in source sequence."""
    labels = (
        grid.session,
        grid.calendar,
        grid.mapping,
        grid.generation,
        grid.clock,
        grid.feature,
        grid.permission,
        *grid.instruments,
        *grid.required_peers,
    )
    if (
        not all(isinstance(v, str) and v for v in labels)
        or not grid.instruments
        or len(set(grid.instruments)) != len(grid.instruments)
        or not all(
            type(t) is int and t >= 0 and t % MINUTE == 0
            for t in (grid.first_close_ms, grid.last_close_ms, *grid.closures)
        )
        or grid.first_close_ms > grid.last_close_ms
        or type(grid.tick) is not int
        or grid.tick <= 0
        or type(grid.delay_ms) is not int
        or not 2_000 <= grid.delay_ms < MINUTE
    ):
        raise ValueError("invalid FX M1 grid")
    events: list[Bar | Quote] = [*bars, *quotes]
    events.sort(key=lambda event: event.sequence)
    history: dict[tuple[str, int], Bar] = {}
    latest: dict[str, Quote] = {}
    rows = []
    index = cursor = 0
    published = 0
    revisions = set()
    for event in events:
        if (
            event.instrument not in grid.instruments
            or type(event.sequence) is not int
            or event.sequence <= cursor
            or type(event.published_ms) is not int
            or event.published_ms < published
        ):
            raise ValueError("ambiguous publication stream")
        cursor, published = event.sequence, event.published_ms
        if isinstance(event, Bar):
            key = (event.instrument, event.close_ms, event.correction)
            if (
                type(event.close_ms) is not int
                or event.close_ms < MINUTE
                or event.close_ms % MINUTE
                or key in revisions
            ):
                raise ValueError("invalid or duplicate bar revision")
            revisions.add(key)
    cursor = 0
    for close in range(grid.first_close_ms, grid.last_close_ms + 1, MINUTE):
        while index < len(events) and events[index].published_ms <= close + grid.delay_ms:
            event = events[index]
            cursor = event.sequence
            index += 1
            if isinstance(event, Bar):
                history[event.instrument, event.close_ms] = event
            else:
                latest[event.instrument] = event
        for instrument in grid.instruments:
            rows.append(_assess(grid, instrument, close, cursor, history, latest.get(instrument)))
    return Coverage(
        grid,
        tuple(e for e in events if isinstance(e, Bar)),
        tuple(e for e in events if isinstance(e, Quote)),
        tuple(rows),
    )


def replay(data: bytes) -> Coverage:
    """Rebuild and compare the canonical inputs and all derived coverage records."""
    doc = json.loads(data)
    fields = doc["grid"]
    for key in ("instruments", "required_peers", "closures"):
        fields[key] = tuple(fields[key])
    bars = [Bar(**{**b, "bid": tuple(b["bid"]), "ask": tuple(b["ask"])}) for b in doc["bars"]]
    quotes = [Quote(**{**q, "peers": tuple(tuple(p) for p in q["peers"])}) for q in doc["quotes"]]
    result = detect(Grid(**fields), bars, quotes)
    if result.export() != data:
        raise ValueError("coverage replay mismatch")
    return result


@dataclass(frozen=True)
class Branch:
    name: str
    revision: str
    blocked_reason: str | None = None


def dispositions(parent: Parent, branches: Iterable[Branch]) -> tuple[dict, ...]:
    """Attach portfolio eligibility only after the independent parent exists."""
    rows = {}
    for branch in branches:
        if not branch.name or not branch.revision or branch.name in rows or branch.blocked_reason == "":
            raise ValueError("invalid branch evidence")
        rows[branch.name] = dict(
            formation_id=parent.formation_id,
            snapshot_digest=parent.snapshot_digest,
            eligible=branch.blocked_reason is None,
            **asdict(branch),
        )
    return tuple(rows.values())
