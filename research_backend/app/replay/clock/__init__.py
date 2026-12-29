"""Pure eligibility checks for a single session and instrument. No paper commands."""
from dataclasses import dataclass
from typing import Literal, cast

from .records import Access, Delivery, Order, Quote, Request, Tick, require


@dataclass(frozen=True, slots=True)
class Decision:
    status: Literal["PROVEN", "DENIED", "UNKNOWN"]
    reason: str
    quote_id: str | None = None

    @property
    def net_cents(self) -> int | None:
        # Permission alone proves no cash effect. Only a veto proves a no-trade.
        return 0 if self.status == "DENIED" else None


def _veto(at: Tick, access: Access, record: Request | Order) -> str | None:
    if not access.venue_open or not access.open_ms <= at.ms < access.cutoff_ms or record.session != access.session:
        return "VENUE_CLOSED"
    if not access.consent or record.permission != access.permission:
        return "PERMISSION"
    if not access.grant_from_ms <= at.ms < access.grant_until_ms:
        return "GRANT"
    if at.ms >= access.observer_until_ms:
        return "OBSERVER"
    if not (access.allow_entry if isinstance(record, Order) else access.allow_reserve):
        return "SCOPE"
    return None


def _market(quote: Quote, tick: Tick, access: Access) -> Decision:
    if quote.observed_ms < access.open_ms or tick.ms - quote.observed_ms > access.max_age_ms:
        return Decision("DENIED", "STALE")
    if quote.peers_fresh is False:
        return Decision("DENIED", "STALE_PEERS")
    if quote.peers_fresh is None:
        return Decision("UNKNOWN", "PEER_MARKS")
    return Decision("PROVEN", "ELIGIBLE", quote.quote_id)


def reserve(request: Request, delivery: Delivery | None, quote: Quote, tick: Tick, access: Access,
            *, snapshot_digest: str, touch: bool, superseded: bool = False, latency_ms: int = 250) -> Decision:
    """Check this tick only. A later poll cannot change what was visible here."""
    require(type(touch) is bool and type(superseded) is bool)
    require(type(latency_ms) is int and latency_ms >= 0)
    if veto := _veto(tick, access, request):
        return Decision("DENIED", veto)
    if tick.ms + latency_ms >= access.cutoff_ms:
        return Decision("DENIED", "ENTRY_CUTOFF")
    if tick.ms >= request.expiry_ms or superseded:
        return Decision("DENIED", "REVIEW_EXPIRED")
    if not touch or quote.observed_ms < request.close_ms:
        return Decision("DENIED", "NO_TOUCH")
    if request.snapshot_digest != snapshot_digest:
        return Decision("UNKNOWN", "SNAPSHOT_MISMATCH")
    visible = quote.publication.visible(tick)
    if visible is False:
        return Decision("DENIED", "QUOTE_NOT_VISIBLE")
    market = _market(quote, tick, access)
    if market.status == "DENIED":
        return market
    if not delivery or (request.request_id, request.consumer, request.permission) != (
        delivery.request_id, delivery.consumer, delivery.permission
    ):
        return Decision("UNKNOWN", "DELIVERY")
    require(delivery.finished_ms >= request.start_ms)
    delivered = delivery.first_visible.visible(tick)
    if delivered is False:
        return Decision("DENIED", "NOT_DELIVERED_YET")
    if delivery.verdict != "PASS" or delivery.error is not None:
        return Decision("DENIED", "INVALID" if delivery.error is not None else delivery.verdict)
    if quote.observed_ms < delivery.finished_ms + int(request.strict_after):
        return Decision("DENIED", "PREMATURE_QUOTE")
    if None in (visible, delivered, delivery.publication.visible(delivery.first_visible)):
        return Decision("UNKNOWN", "PUBLICATION_ORDER")
    return market


def entry(order: Order, quotes: tuple[Quote, ...], tick: Tick, access: Access, *, complete: bool) -> Decision:
    """Check the first eligible publication from a frozen, single-instrument quote prefix."""
    require(type(complete) is bool and tick.ms >= order.submitted.ms)
    if veto := _veto(tick, access, order):
        return Decision("DENIED", veto)
    if tick.ms >= order.expiry_ms:
        return Decision("DENIED", "ORDER_EXPIRED")
    earliest = order.submitted.ms + max(1, order.latency_ms)
    if tick.ms < earliest:
        return Decision("DENIED", "LATENCY")
    if not complete:
        return Decision("UNKNOWN", "QUOTE_COVERAGE")
    require(len({q.quote_id for q in quotes}) == len(quotes))
    candidates = [q for q in quotes if q.observed_ms >= earliest and q.publication.visible(tick) is not False]
    if not candidates:
        return Decision("DENIED", "NO_QUOTE")
    first_ms = min(q.publication.ms for q in candidates)
    batch = [q for q in candidates if q.publication.ms == first_ms]
    if len(batch) > 1:
        sequences = {q.publication.seq for q in batch}
        if None in sequences or len(sequences) != len(batch):
            return Decision("UNKNOWN", "QUOTE_ORDER")
        quote = min(batch, key=lambda q: cast(int, q.publication.seq))
    else:
        quote = batch[0]
    if quote.publication.visible(tick) is None:
        return Decision("UNKNOWN", "QUOTE_ORDER")
    depth = quote.ask_size if order.side == "BUY" else quote.bid_size
    if depth < order.quantity:
        return Decision("DENIED", "DEPTH", quote.quote_id)
    return _market(quote, tick, access)


@dataclass(frozen=True, slots=True)
class Lane:
    instrument: str
    lane: str
    tick: Tick

    def __post_init__(self):
        require(bool(self.instrument) and bool(self.lane) and isinstance(self.tick, Tick))


def order_lanes(events: tuple[Lane, ...], *, rule: Literal["NATIVE_V1", "REGISTERED_V1"],
                registered: tuple[str, ...] = ()) -> tuple[Lane, ...] | None:
    """Order simultaneous, competing increases. None means material history is missing."""
    require(rule in ("NATIVE_V1", "REGISTERED_V1") and len(set(registered)) == len(registered))
    require(len({e.tick.ms for e in events}) <= 1)
    if rule == "NATIVE_V1":
        seq = {e.tick.seq for e in events}
        if len(events) < 2:
            return events
        if None in seq or len(seq) != len(events):
            return None
        return tuple(sorted(events, key=lambda e: cast(int, e.tick.seq)))
    require(len({(e.lane, e.instrument) for e in events}) == len(events))
    return tuple(sorted(events, key=lambda e: (registered.index(e.lane), e.instrument)))


@dataclass(frozen=True, slots=True)
class Uncertainty:
    """Earliest unresolved dependency. Path metrics require their own convergence proof."""
    first: Tick
    reason: str
    affected: frozenset[str] = frozenset({"positions", "pending", "attempts", "cooldowns", "cash", "losses",
                                          "drawdown", "path_net"})

    def cash(self, cents: int) -> int | None:
        return None if "cash" in self.affected else cents

    def converge(self, left: dict[str, bytes], right: dict[str, bytes]) -> "Uncertainty | None":
        """Caller supplies verified canonical projections across the feasible branches."""
        state = self.affected - {"drawdown", "path_net"}
        equal = {k for k in self.affected if isinstance(left.get(k), bytes) and left[k]
                 and isinstance(right.get(k), bytes) and left[k] == right[k]}
        if not state <= equal:
            return self
        remaining = self.affected - equal
        return Uncertainty(self.first, self.reason, remaining) if remaining else None
