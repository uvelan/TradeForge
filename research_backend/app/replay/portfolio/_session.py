"""Synthetic session state. Every simulate() call creates a separate ledger."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal

from ..clock import Decision, Order, Quote, Tick, Uncertainty, entry
from ..opportunities import Parent
from .records import UNITS, Check, Event, Limits, Overlay, Posting, Report, Result, Review


@dataclass
class Hold:
    parent: Parent
    order: Order
    stop: int
    target: int
    risk: int
    price: int = 0
    opened: int = 0
    interrupted: bool = False
    trigger: str = ""
    requested: int = 0

    @property
    def sign(self) -> int:
        return 1 if self.parent.side == "BUY" else -1


def _breach(p: Parent, q: Quote) -> str:
    if (q.bid < p.low if p.side == "BUY" else q.bid > p.high):
        return "FVG_INVALIDATED"
    return "FVG_BELOW_SPREAD" if q.ask - q.bid > p.high - p.low else ""


class Unknown(Exception):
    def __init__(self, tick: Tick, reason: str):
        self.state = Uncertainty(tick, reason)


class Session:
    def __init__(self, parents: tuple[Parent, ...], limits: Limits, review: Review | None, overlay: Overlay | None):
        self.parents, self.limits, self.review, self.overlay = parents, limits, review, overlay
        self.cash = self.peak = limits.capital_cents
        self.worst = self.high = 0
        self.holds: dict[str, Hold] = {}
        self.results: dict[str, Result] = {}
        self.reasons: dict[str, str] = {}
        self.away = {p.formation_id for p in parents if p.away}
        self.attempts: Counter[str] = Counter()
        self.cooldown: dict[str, int] = defaultdict(int)
        self.postings: list[Posting] = []
        self.interrupted = False

    @property
    def held(self) -> int:
        return sum(h.risk for h in self.holds.values())

    def post(self, p: Parent, tick: Tick, action: str, reason: str = "", quote: Quote | None = None):
        opened = sum(bool(h.price) for h in self.holds.values())
        self.high = max(self.high, len(self.holds))
        self.peak = max(self.peak, self.cash)
        self.worst = max(self.worst, self.peak - self.cash)
        self.postings.append(Posting(len(self.postings) + 1, tick, p.formation_id, action, reason,
                                     quote.quote_id if quote else None, len(self.holds) - opened, opened,
                                     self.held, self.cash))

    def no_trade(self, p: Parent, reason: str):
        self.results[p.formation_id] = Result(p.formation_id, p.close_ms, "no_trade", reason, 0, "simulated")

    def cancel(self, h: Hold, tick: Tick, reason: str):
        del self.holds[h.parent.formation_id]
        self.no_trade(h.parent, reason)
        self.post(h.parent, tick, "CANCELLED", reason)

    def ceiling(self, h: Hold, risk: int, tick: Tick, filling: bool) -> str | None:
        limits, symbol = self.limits, h.parent.instrument
        if not filling:
            if any(other.parent.instrument == symbol for other in self.holds.values()):
                return "BUSY"
            if len(self.holds) >= limits.slots:
                return "SLOTS"
            if self.attempts[symbol] >= limits.attempts:
                return "ATTEMPTS"
            if tick.ms < self.cooldown[symbol]:
                return "COOLDOWN"
        if any(other.interrupted for other in self.holds.values()):
            return "UNPRICED"
        if filling and risk > h.risk:
            return "RISK_INCREASE"
        projected = self.held + risk - (h.risk if filling else 0)
        if projected > min(limits.max_risk_cents, self.cash):
            return "RISK_LIMIT"
        if limits.capital_cents - self.cash + projected > limits.loss_limit_cents:
            return "LOSS_LIMIT"
        if self.peak - self.cash + projected > limits.drawdown_limit_cents:
            return "DRAWDOWN"
        return None

    def check(self, h: Hold, tick: Tick, q: Quote, risk: int,
              stage: Literal["proposal", "recheck", "reservation", "fill"]) -> str | None:
        native = self.ceiling(h, risk, tick, stage == "fill")
        if self.overlay is None:
            return native
        view = Check(h.parent.formation_id, stage, tick, len(self.postings),
                     tuple(k for k, item in self.holds.items() if not item.price),
                     tuple(k for k, item in self.holds.items() if item.price),
                     tuple(k for k, item in self.holds.items() if item.interrupted),
                     self.held, self.limits.capital_cents, q.ask - q.bid, native)
        verdict = self.overlay(view)
        if native:
            return native
        return self.verdict(tick, verdict)

    @staticmethod
    def verdict(tick: Tick, decision: Decision) -> str | None:
        if decision.status == "UNKNOWN":
            raise Unknown(tick, decision.reason)
        if decision.status == "DENIED" and decision.reason:
            return decision.reason
        if decision.status != "PROVEN":
            raise ValueError("invalid review or overlay decision")
        return None

    def propose(self, p: Parent, event: Event, q: Quote) -> Hold | None:
        key, t, a = p.formation_id, event.tick, event.access
        l = self.limits
        if q.observed_ms < p.close_ms:
            return None
        if breach := _breach(p, q):
            # A later breach ends the window but cannot rewrite a prior eligible touch's veto.
            self.no_trade(p, self.reasons.get(key, breach))
            return None
        sign = 1 if p.side == "BUY" else -1
        distance = q.bid - p.high if sign == 1 else p.low - q.bid
        if distance > 0:
            self.away.add(key)
            return None
        if distance == 0 and key not in self.away:
            return None
        if not a.venue_open or t.ms + l.latency_ms >= a.cutoff_ms or q.observed_ms < a.open_ms:
            self.reasons[key] = "ENTRY_CUTOFF"
            return None
        if not (a.consent and a.allow_reserve and a.grant_from_ms <= t.ms < min(a.grant_until_ms, a.observer_until_ms)):
            self.reasons[key] = "PERMISSION"
            return None
        if t.ms - q.observed_ms > a.max_age_ms or q.peers_fresh is False:
            self.reasons[key] = "STALE"
            return None
        price = (q.ask + l.slip) if sign == 1 else (q.bid - l.slip)
        order = Order(t, a.session, a.permission, p.side, UNITS, a.cutoff_ms, l.latency_ms)
        h = Hold(p, order, price-sign*l.stop, price+sign*l.target, l.stop+l.slip+2*l.fee_cents)
        if min(h.stop, h.target) <= l.slip or l.stop <= q.ask-q.bid+l.slip:
            self.reasons[key] = "INVALID_LEVELS"
            return None
        if reason := self.check(h, t, q, h.risk, "proposal"):
            self.reasons[key] = reason
            return None
        if self.review and (reason := self.verdict(t, self.review(p, event))):
            self.reasons[key] = reason
            return None
        if q.peers_fresh is None:
            raise Unknown(t, "PEER_MARKS")
        return h

    def reserve(self, h: Hold, tick: Tick, q: Quote):
        key = h.parent.formation_id
        for stage in ("recheck", "reservation"):
            if reason := self.check(h, tick, q, h.risk, stage):
                self.reasons[key] = reason
                return
        self.holds[key] = h
        self.attempts[h.parent.instrument] += 1
        self.post(h.parent, tick, "RESERVED", quote=q)

    def fill(self, h: Hold, event: Event):
        tick, q = event.tick, event.quote
        if event.interrupted or event.flatten:
            self.cancel(h, tick, "INTERRUPTED" if event.interrupted else "FLATTEN")
            return
        decision = entry(h.order, (q,) if q else (), tick, event.access, complete=event.complete)
        if decision.reason in ("LATENCY", "NO_QUOTE"):
            return
        if reason := self.verdict(tick, decision):
            self.cancel(h, tick, reason)
            return
        assert q is not None
        if breach := _breach(h.parent, q):
            self.cancel(h, tick, breach)
            return
        l = self.limits
        price = q.ask + l.slip if h.sign == 1 else q.bid - l.slip
        loss = h.sign * (price - h.stop)
        risk = loss + l.slip + 2 * l.fee_cents
        if loss <= q.ask - q.bid + l.slip:
            self.cancel(h, tick, "INVALID_LEVELS")
        elif reason := self.check(h, tick, q, risk, "fill"):
            self.cancel(h, tick, reason)
        else:
            h.opened, h.price, h.risk = q.observed_ms, price, risk - l.fee_cents
            self.cash -= l.fee_cents
            self.post(h.parent, tick, "OPEN", quote=q)

    def protect(self, h: Hold, event: Event):
        q, t = event.quote, event.tick
        if event.interrupted:
            if not h.interrupted:
                h.interrupted = True
                h.trigger, h.requested = h.trigger or "RECOVERY", t.ms
                self.post(h.parent, t, "UNPRICED")
            return
        if event.flatten and not h.trigger:
            h.trigger, h.requested = "TIME", t.ms
        if not q or q.observed_ms <= h.opened or (h.interrupted and q.observed_ms <= h.requested):
            return
        side, depth = (q.bid, q.bid_size) if h.sign == 1 else (q.ask, q.ask_size)
        if not h.trigger:
            if h.sign * (side - h.stop) <= 0:
                h.trigger = "STOP"
            elif h.sign * (side - h.target) >= 0:
                h.trigger = "TARGET"
            else:
                return
            h.requested = t.ms
        if depth < UNITS or t.ms - q.observed_ms > event.access.max_age_ms:
            return
        l, p = self.limits, h.parent
        price = side - h.sign * l.slip
        gross = h.sign * (price - h.price)
        fees = 2 * l.fee_cents
        del self.holds[p.formation_id]
        self.cash += gross - l.fee_cents
        self.cooldown[p.instrument] = t.ms + l.cooldown_ms
        self.results[p.formation_id] = Result(p.formation_id, p.close_ms, "settled", h.trigger, gross-fees,
                                              "simulated", h.interrupted, h.requested, h.opened, q.observed_ms,
                                              t.ms, h.price, price, gross, fees)
        self.post(p, t, "CLOSED", h.trigger, q)

    def expire(self, at: int):
        for hold in tuple(self.holds.values()):
            if not hold.price and hold.order.expiry_ms <= at:
                self.cancel(hold, Tick(hold.order.expiry_ms, 0), "ORDER_EXPIRED")
        for p in self.parents:
            k = p.formation_id
            if p.close_ms + 60_000 <= at and k not in self.results and k not in self.holds:
                self.no_trade(p, self.reasons.get(k, "NO_RETEST"))

    def report(self, unknown: Uncertainty | None) -> Report:
        for p in self.parents:
            key = p.formation_id
            if key not in self.results:
                if unknown is None:
                    raise ValueError("incomplete simulation")
                self.results[key] = Result(key, p.close_ms, "unknown", unknown.reason, None, "unknown",
                                           key in self.holds and self.holds[key].interrupted)
        results = tuple(self.results[p.formation_id] for p in self.parents)
        if unknown:
            return Report(results, tuple(self.postings), None, None, None, unknown, self.interrupted)
        if self.holds or self.cash != self.limits.capital_cents + sum(r.net_cents or 0 for r in results):
            raise ValueError("session failed to reconcile")
        return Report(results, tuple(self.postings), self.cash, self.high, self.worst, None, self.interrupted)
