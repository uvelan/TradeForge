"""Offline FX_GAP_V1 simulation for a complete, frozen single-session tape."""

from itertools import groupby

from ..clock import Quote, Tick
from ..opportunities import Parent
from ._session import Hold, Session, Unknown
from .records import Check, Event, Limits, Overlay, Posting, Report, Result, Review

__all__ = ["Check", "Event", "Limits", "Overlay", "Posting", "Report", "Result", "Review", "simulate"]


def _cycle(state: Session, tick: Tick, batch: tuple[Event, ...]):
    # REGISTERED_V1 with a single strategy lane and stable instrument order.
    by_symbol = {e.instrument: e for e in batch}
    if len(by_symbol) != len(batch):
        raise ValueError("duplicate instrument tick")
    state.expire(tick.ms)
    for item in batch:
        state.interrupted |= item.interrupted
        if not item.complete:
            raise Unknown(tick, "QUOTE_COVERAGE")
        if item.quote and item.quote.publication.visible(tick) is None:
            raise Unknown(tick, "PUBLICATION_ORDER")
    for opened in (True, False):
        for hold in tuple(state.holds.values()):
            event = by_symbol.get(hold.parent.instrument)
            if event is not None and bool(hold.price) == opened:
                if opened:
                    state.protect(hold, event)
                else:
                    state.fill(hold, event)
    proposals: list[tuple[Hold, Quote]] = []
    for p in state.parents:
        if p.close_ms > tick.ms or p.formation_id in state.holds or p.formation_id in state.results:
            continue
        event = by_symbol.get(p.instrument)
        if event and event.quote and not event.flatten:
            if candidate := state.propose(p, event, event.quote):
                proposals.append((candidate, event.quote))
    for hold, quote in sorted(proposals, key=lambda pair: pair[0].parent.instrument):
        state.reserve(hold, tick, quote)


def simulate(parents: tuple[Parent, ...], events: tuple[Event, ...], limits: Limits, *,
             review: Review | None = None, overlay: Overlay | None = None) -> Report:
    """Inputs must include all acting ticks and eligible quotes from parent availability to session end.

    Supply one fresh quote per instrument per cycle, and explicit flatten ticks for time exits.
    Review receives valid retests, never authority to change the direction or fill price.
    Signal known outages with interrupted and missing history with complete=False.
    """
    keys = {(p.instrument, p.close_ms) for p in parents}
    if len(keys) != len(parents) or len({p.formation_id for p in parents}) != len(parents):
        raise ValueError("duplicate formation")
    for p in parents:
        if (not p.formation_id or not p.snapshot_digest or p.side not in ("BUY", "SELL")
                or not p.instrument or type(p.away) is not bool
                or any(type(v) is not int for v in (p.close_ms, p.low, p.high))
                or p.close_ms < 0 or not 0 < p.low < p.high):
            raise ValueError("invalid formation")
    if len({e.access.session for e in events}) > 1:
        raise ValueError("mixed sessions")
    quotes = [(e.instrument, e.quote.quote_id) for e in events if e.quote]
    if len(set(quotes)) != len(quotes):
        raise ValueError("duplicate quote")
    ordered = tuple(sorted(parents, key=lambda p: (p.close_ms, p.instrument)))
    state = Session(ordered, limits, review, overlay)
    timeline = sorted(events, key=lambda e: (e.tick.ms, e.tick.seq or 0, e.instrument))
    missing = {p.instrument for p in parents} - {e.instrument for e in events}
    first_missing = min((p.close_ms for p in parents if p.instrument in missing), default=None)
    try:
        for tick, group in groupby(timeline, key=lambda e: e.tick):
            if first_missing is not None and first_missing <= tick.ms:
                raise Unknown(Tick(first_missing, None), "MISSING_TAPE")
            if tick.seq is None:
                raise Unknown(tick, "TICK_ORDER")
            _cycle(state, tick, tuple(group))
        if first_missing is not None:
            raise Unknown(Tick(first_missing, None), "MISSING_TAPE")
        # Explicit full-session contract. Pending orders expire, open positions require actual exit marks.
        state.expire(2**53 - 1)
        if state.holds:
            raise Unknown(timeline[-1].tick, "UNSETTLED")
    except Unknown as exc:
        return state.report(exc.state)
    return state.report(None)
