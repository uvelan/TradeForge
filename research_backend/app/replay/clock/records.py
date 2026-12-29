"""Immutable UTC millisecond records for offline FX timing experiments."""
from dataclasses import dataclass, fields


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid event record")


class _Record:
    __slots__ = ()

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            require(isinstance(value, field.type))
            if field.type is int or type(value) is int:
                require(type(value) is int and 0 <= value < 2**53)
            if field.type is str:
                require(bool(value.strip()))


@dataclass(frozen=True, slots=True)
class Tick(_Record):
    ms: int
    seq: int | None

    def __post_init__(self):
        _Record.__post_init__(self)
        require(self.seq is None or type(self.seq) is int)

    def visible(self, at: "Tick") -> bool | None:
        if self.ms != at.ms:
            return self.ms < at.ms
        return None if self.seq is None or at.seq is None else self.seq <= at.seq


@dataclass(frozen=True, slots=True)
class Request(_Record):
    request_id: str
    snapshot_digest: str
    inputs: bytes
    model: str
    prompt: str
    consumer: str
    policy: str
    schema: str
    session: str
    permission: str
    close_ms: int
    requested_ms: int
    enqueued_ms: int
    queue_order: int
    start_ms: int
    expiry_ms: int
    strict_after: bool

    def __post_init__(self):
        _Record.__post_init__(self)
        require(bool(self.inputs) and self.close_ms <= self.requested_ms <= self.enqueued_ms <= self.start_ms)
        require(self.requested_ms < self.expiry_ms <= self.close_ms + 60_000)


@dataclass(frozen=True, slots=True)
class Delivery(_Record):
    request_id: str
    consumer: str
    permission: str
    finished_ms: int
    publication: Tick
    first_visible: Tick
    verdict: str
    error: str | None = None

    def __post_init__(self):
        _Record.__post_init__(self)
        require(self.finished_ms <= self.publication.ms and self.publication.visible(self.first_visible) is not False)
        require(self.verdict in ("PASS", "SKIP", "INVALID"))


@dataclass(frozen=True, slots=True)
class Quote(_Record):
    quote_id: str
    observed_ms: int
    received_ms: int
    publication: Tick
    bid: int
    ask: int
    bid_size: int
    ask_size: int
    peers_fresh: bool | None

    def __post_init__(self):
        _Record.__post_init__(self)
        require(self.observed_ms <= self.received_ms <= self.publication.ms and 0 < self.bid <= self.ask)


@dataclass(frozen=True, slots=True)
class Access(_Record):
    session: str
    open_ms: int
    cutoff_ms: int
    venue_open: bool
    consent: bool
    permission: str
    grant_from_ms: int
    grant_until_ms: int
    observer_until_ms: int
    allow_reserve: bool
    allow_entry: bool
    max_age_ms: int

    def __post_init__(self):
        _Record.__post_init__(self)
        require(self.open_ms < self.cutoff_ms and self.grant_from_ms < self.grant_until_ms)


@dataclass(frozen=True, slots=True)
class Order(_Record):
    submitted: Tick
    session: str
    permission: str
    side: str
    quantity: int
    cutoff_ms: int
    latency_ms: int = 250

    def __post_init__(self):
        _Record.__post_init__(self)
        require(self.side in ("BUY", "SELL") and self.quantity > 0 and self.submitted.ms < self.cutoff_ms)

    @property
    def expiry_ms(self) -> int:
        return min(self.cutoff_ms, self.submitted.ms + 30_000)
