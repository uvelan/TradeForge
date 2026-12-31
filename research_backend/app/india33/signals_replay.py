"""Daily proxy for seeded historical positions. No authority to purchase or settle.

Corrections replace the observation in the revised path only. The original
events and all earlier as-of queries remain reproducible.
"""

from dataclasses import asdict, dataclass
from fractions import Fraction
from math import ceil

from .signals_screen import positive, require


def trail(prior, high, atr, tick):
    positive(prior, tick)
    require(prior % tick == 0 and high > 0 and atr > 0, "Invalid stop or ATR")
    return max(prior, ceil((Fraction(high) - 2 * Fraction(atr)) / tick) * tick)


@dataclass(frozen=True)
class Holding:
    stop: int
    high: Fraction
    atr: Fraction
    tick: int
    units: Fraction = Fraction(1)
    due: bool = False

    def close(self, close, atr):
        """Compute only the next session's barrier after recording this close."""
        positive(close)
        high = max(close, self.high)
        stop = trail(self.stop, high, atr, self.tick)
        return Holding(stop, high, atr, self.tick, self.units, self.due or close <= stop)

    def split(self, new, old, tick):
        positive(new, old, tick)
        ratio = Fraction(new, old)
        return Holding(
            ceil(self.stop / ratio / tick) * tick,
            self.high / ratio,
            self.atr / ratio,
            tick,
            self.units * ratio,
            self.due,
        )


@dataclass(frozen=True)
class Event:
    receipt: str
    session: int
    known: int
    issuer: str
    kind: str
    price: int | None = None
    supersedes: str | None = None
    new: int = 1
    old: int = 1
    tick: int = 1


def proxy(holdings, pending, events, *, cutoff=None):
    """Missing observations are explicit calendar events from a complete session manifest."""
    order = ("split", "missing", "open", "mandatory", "cancel")
    history = {}
    active = {}
    for event in sorted(events, key=lambda e: (e.known, e.receipt)):
        if cutoff is not None and event.known >= cutoff:
            continue
        require(event.kind in order and event.receipt and event.issuer, "Invalid proxy event")
        if event.receipt in history:
            require(history[event.receipt] == event, "Disputed event")
            continue
        if event.supersedes:
            prior = active.pop(event.supersedes, None)
            require(
                prior
                and prior.known < event.known
                and prior.issuer == event.issuer
                and prior.session == event.session
                and (prior.kind == event.kind or {prior.kind, event.kind} == {"missing", "open"}),
                "Invalid amendment",
            )
        history[event.receipt] = active[event.receipt] = event

    levels, waiting = dict(holdings), set(pending)
    missing, reductions, gaps, seen = set(), set(), {}, set()
    for e in sorted(active.values(), key=lambda e: (e.session, order.index(e.kind), e.known, e.receipt)):
        key = (e.session, e.issuer, "open" if e.kind == "missing" else e.kind)
        require(key not in seen, "Conflicting session")
        seen.add(key)
        if e.kind == "cancel":
            waiting.discard(e.issuer)
            continue
        require(e.issuer in levels, "New acquisitions disabled")
        if e.issuer in missing or e.issuer in gaps:
            continue
        if e.kind == "missing":
            missing.add(e.issuer)
        elif e.kind == "split":
            positive(e.new, e.old, e.tick)
            levels[e.issuer] = ceil(Fraction(levels[e.issuer] * e.old, e.new * e.tick)) * e.tick
        elif e.kind == "open":
            positive(e.price)
            if e.price <= levels[e.issuer]:
                gaps[e.issuer] = e.price
                reductions.add(e.issuer)
        else:
            reductions.add(e.issuer)

    return dict(
        mode="daily proxy",
        levels=levels,
        unresolved=sorted(missing),
        pending=sorted(waiting),
        reductions=sorted(reductions),
        gaps=gaps,
        receipts=[asdict(x) for x in history.values()],
    )
