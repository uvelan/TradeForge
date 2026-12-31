"""Durable rehearsal of one isolated FX paper book. Never opens an operational store.

The registrar supplies authenticated grants, native decisions and reconciliation
receipts. No worker or broker adapter. v1 recovery refuses these v2 checkpoints.
"""

import json
from copy import deepcopy
from dataclasses import asdict, dataclass
from hashlib import sha256
from time import monotonic_ns

from .paper_authority import Guard, Obligation
from .paper_recovery import RecoveryError, Store, _digest, _manifest, _natural, _require, _stage, _text
from .replay.clock import Quote
from .replay.portfolio import Limits, Posting
from .replay.portfolio.records import UNITS

TERMS = Limits(1_000_000, 2, 218, 218, 218, 1, 60_000)
RESERVE = TERMS.stop + TERMS.slip + 2 * TERMS.fee_cents
DAY = 86_400_000


@dataclass(frozen=True)
class Registration:
    run: str
    pool: str
    source: str
    policy_sha256: str
    start: int
    rollover: int

    def __post_init__(self):
        _require(
            _text(self.run, self.pool, self.source, self.policy_sha256)
            and len(self.policy_sha256) == 64
            and set(self.policy_sha256) <= set("0123456789abcdef")
            and _natural(self.start, self.rollover)
            and self.start < self.rollover < self.start + DAY,
            "missing registration",
        )

    def bind(self, policy: bytes):
        _require(sha256(policy).hexdigest() == self.policy_sha256, "registration changed")
        window = json.loads(policy)
        _require(
            window["id"] == self.run
            and window["start"] == self.start
            and window["end"] == self.start + DAY
            and window["entry_cutoff"] == self.start + DAY - 300000
            and self.pool in window["policy"]["books"]
            and _digest(window["policy"]["limits"]) == _digest(asdict(TERMS))
            and window["policy"]["risk_per_order_cents"] == RESERVE
            and window["policy"]["max_spread_points"] == 10,
            "unsupported policy",
        )
        return tuple(window["policy"]["pairs"])


@dataclass(frozen=True)
class Evidence:
    """Stable source identity excludes processing time and the current owner."""

    registration: Registration
    key: str
    action: str
    at: int
    intent: str = ""
    pair: str = ""
    amount: int = 0
    price: int = 0
    side: str = ""
    quote: Quote | None = None
    native: Posting | None = None
    close_ms: int = 0
    continuous_since: int | None = None


def inventory(state):
    return tuple(
        Obligation(p["pair"], key, p["pending"], p["open"])
        for key, p in sorted(state["intents"].items())
        if p["pending"] or p["open"]
    )


def outstanding(s):
    return sum(p["reserve"] for p in s["intents"].values())


def cancelled_flat(s):
    return (
        s["stopped"]
        and s["boundary"] is not None
        and not s["conflict"]
        and not outstanding(s)
        and not inventory(s)
        and all(p["final"] and not p["unsettled"] and not p["due"] for p in s["intents"].values())
    )


def remaining(expiry, wall, elapsed, previous):
    """Countdown at a monotonic sample, or elapsed=0 on a trusted restart."""
    _require(_natural(expiry, wall, elapsed, previous), "clock uncertain")
    return max(0, min(expiry - wall, previous - elapsed))


class Rehearsal:
    def __init__(self, store: Store, registration: Registration, window: bytes, *, timer=monotonic_ns):
        self.store, self.registration = store, registration
        self.pairs = registration.bind(window)
        self._timer = timer

    def _remaining(self, p, now):
        # The replay supplies the same monotonic timebase on recovery. A reset
        # or a reversed sample cannot be used to extend the fixed deadline.
        elapsed = self._timer() // 1_000_000 - p["submitted_mono"]
        return remaining(p["expiry"], now, elapsed, p["expiry"] - p["submitted"])

    def start(self, guard: Guard):
        r = self.registration
        state = dict(
            version=2,
            source=r.source,
            pool=r.pool,
            generation=1,
            revision=1,
            cursor=0,
            registration=asdict(r),
            stopped=False,
            cutoff=None,
            boundary=None,
            conflict=False,
            last_ms=r.start,
            last_id=None,
            attempts=[],
            intents={},
            receipts={},
            net=0,
            peak=0,
            win=False,
            alerts=[],
        )
        with self.store._lock() as db:
            _require(self.store._raw(db) is None, "already registered")
            self.store._save(db, state, lambda: self._owner(state, guard))
        return state

    def _load(self, db):
        data = self.store._raw(db)
        _require(data is not None, "missing checkpoint")
        doc = json.loads(data)
        s = doc["state"]
        _require(
            s["version"] == 2 and doc["manifest"] == _manifest(s) and s["registration"] == asdict(self.registration),
            "invalid checkpoint",
        )
        return s

    def read(self):
        with self.store._lock() as db:
            return self._load(db)

    def _owner(self, s, guard, *, boundary=None):
        r = self.registration
        trusted = guard.checkpoint_time(inventory(s)) if isinstance(guard, Guard) else None
        _require(
            trusted is not None and (boundary is None or boundary <= trusted),
            "owner unavailable",
        )
        pin = guard.binding
        _require(
            (pin.pool, pin.session, pin.source, pin.policy, pin.generation)
            == (r.pool, r.run, r.source, r.policy_sha256, s["generation"])
            and pin.reconciled
            and pin.trusted
            and pin.inventory == inventory(s),
            "owner scope mismatch",
        )
        return trusted

    def handoff(self, guard, successor, revision, last_id, checkpoint_digest):
        with self.store._lock() as db:
            s = self._load(db)
            _require(
                s["revision"] == revision and last_id == s["last_id"] and _digest(s) == checkpoint_digest,
                "reconcile again",
            )
            new = dict(s, generation=s["generation"] + 1, revision=revision + 1)

            def authorize():
                self._owner(s, guard)
                self._owner(new, successor)
                for p in inventory(s):
                    _require(
                        successor("OBSERVE", s["pool"], p.instrument, None, 0) is None, "missing successor observation"
                    )
                    action, qty = ("REDUCE", p.remaining) if p.remaining else ("CANCEL", p.pending)
                    _require(
                        successor(action, s["pool"], p.instrument, p.reservation, qty) is None,
                        "missing successor protection",
                    )
                    if p.remaining and p.pending:
                        _require(
                            successor("CANCEL", s["pool"], p.instrument, p.reservation, p.pending) is None,
                            "missing successor cancellation",
                        )

            self.store._save(db, new, authorize)
            return new

    def post(self, guard, revision, event, *, now, fault=None):
        with self.store._lock() as db:
            s = self._load(db)
            trusted = self._owner(s, guard)
            reported = now
            if event.action == "STOP":
                now = trusted
            _require(
                event.registration == self.registration
                and _text(event.key)
                and _natural(now, event.at, event.amount, event.price, event.close_ms)
                and (event.action == "STOP" or event.at <= now),
                "unverified receipt",
            )
            digest = _digest([s["registration"], asdict(event)])
            prior = s["receipts"].get(event.key)
            if prior and prior["digest"] == digest:
                return prior
            new = dict(deepcopy(s), revision=s["revision"] + 1, boundary=None)
            intent = s["intents"].get(event.intent)
            late_conflict = event.action == "LATE" and (
                intent is None
                or event.pair != intent["pair"]
                or event.side not in ("", "BUY" if intent["sign"] == 1 else "SELL")
                or not 0 < event.amount <= intent["pending"]
                or not intent["submitted"] <= event.at < intent["expiry"]
                or event.price == 0
            )
            if prior or late_conflict:
                self._owner(s, guard)
                _require(
                    guard("OBSERVE", s["pool"], event.pair or self.pairs[0], None, 0) is None, "unverified conflict"
                )
                if any(a.get("digest") == digest for a in s["alerts"]):
                    raise ValueError("conflicting event")
                new["conflict"] = True
                new["alerts"].append(
                    dict(reason="CONFLICT", key=event.key, digest=digest, event=asdict(event), posted_ms=trusted)
                )
                self.store._save(db, new, lambda: self._owner(s, guard))
                raise ValueError("conflicting event")
            _require(s["revision"] == revision, "reconcile again")
            action = event.action
            if action == "STOP":
                new.update(stopped=True, cutoff=s["cutoff"] if s["stopped"] else now)
            else:
                _require(now >= s["last_ms"], "clock reversal")
                try:
                    self._apply(new, event, now)
                except RecoveryError:
                    self._unresolved(db, s, event, guard, trusted, "UNPRICED")
                    raise
            new.update(last_id=event.key, last_ms=max(s["last_ms"], now))
            receipt = dict(
                digest=digest,
                event=asdict(event),
                posted_ms=now,
                generation=s["generation"],
                revision=revision + 1,
                net=new["net"],
                committed=outstanding(new),
            )
            if action == "STOP" and reported != trusted:
                receipt["reported_ms"] = reported
            new["receipts"][event.key] = receipt

            def authorize():
                _stage(fault, "before_commit")
                if action == "STOP":
                    self._owner(s, guard)
                    return
                if action in ("RESERVE", "FILL"):
                    _require(self._remaining(new["intents"][event.intent], now) > 0, "expired at commit")
                if action in ("RESERVE", "FILL", "REDUCE"):
                    q = event.quote
                    reason = guard.authorize_checkpoint(
                        "REDUCE" if action == "REDUCE" else "INCREASE",
                        s["pool"],
                        event.pair,
                        None if action == "RESERVE" else event.intent,
                        event.amount,
                        now,
                        (q.observed_ms, q.received_ms, 10000),
                    )
                elif action == "CANCEL":
                    reason = guard.authorize_checkpoint(
                        "CANCEL", s["pool"], event.pair, event.intent, event.amount, now
                    )
                else:
                    reason = guard.authorize_checkpoint("OBSERVE", s["pool"], event.pair, None, 0, now)
                _require(reason is None, reason or "denied")

            try:
                self.store._save(db, new, authorize)
            except RecoveryError:
                self._unresolved(db, s, event, guard, trusted, "REDUCTION_DENIED")
                raise
            _stage(fault, "after_commit")
            return receipt

    def _unresolved(self, db, state, event, guard, now, reason):
        # Do not commit any tentative reduction when authorization fails.
        if event.action != "REDUCE":
            return
        original = deepcopy(state)
        p = original["intents"].get(event.intent)
        if not p or not p["open"] or p["pair"] != event.pair:
            return
        if any(a["key"] == event.key and a["reason"] == reason for a in original["alerts"]):
            return
        p.update(due=True)
        p.setdefault("requested", now)
        original["alerts"].append(dict(reason=reason, key=event.key, posted_ms=now))
        original.update(revision=state["revision"] + 1, last_ms=max(state["last_ms"], now), boundary=None)
        self.store._save(db, original, lambda: self._owner(state, guard))

    def _apply(self, s, e, now):
        action, qty, q = e.action, e.amount, e.quote
        _require(e.pair in self.pairs and _text(e.intent), "unknown listing or intent")
        if action in ("RESERVE", "FILL"):
            self._admit(s, e, now)
            return
        p = s["intents"].get(e.intent)
        _require(p is not None and p["pair"] == e.pair and e.at >= p["submitted"], "unbound intent")
        if action in ("REJECT", "CANCEL"):
            _require(qty == p["pending"] > 0, "unconfirmed quantity")
            p["rejected"] = action == "REJECT"
            if action == "CANCEL":
                p["pending"] = 0
        elif action == "LATE":
            _require(
                s["stopped"] and 0 < qty <= p["pending"] and e.price > 0 and e.at < p["expiry"],
                "unproven prior commitment",
            )
            p["pending"] -= qty
            p["open"] += qty
            p["basis"] += qty * e.price
            p["opened"] = max(p["opened"], e.at)
            p["late_receipt_ms"] = now
            p["due"] = True
        elif action == "INTERRUPT":
            _require(p["open"] > 0, "no inventory")
            p.update(due=True, interrupted=now)
            p.setdefault("requested", now)
            s["alerts"].append(dict(reason="UNPRICED", key=e.key))
        elif action == "REDUCE":
            _require(
                qty == p["open"] > 0
                and q
                and q.observed_ms
                > max(p["opened"], p["interrupted"], p.get("late_receipt_ms", 0), p.get("reduced_ms", 0))
                and q.received_ms <= q.publication.ms <= now
                and now - q.observed_ms <= 10000,
                "unpriced reduction",
            )
            sign = p["sign"]
            price, depth = (q.bid, q.bid_size) if sign == 1 else (q.ask, q.ask_size)
            _require(
                depth >= qty and price > TERMS.slip and e.price == price - sign * TERMS.slip, "missing executable side"
            )
            p.setdefault("requested", e.at)
            gross = p.get("gross_millicents", 0) + sign * (qty * e.price - p["basis"])
            p.update(open=0, due=False, unsettled=True, basis=0, gross_millicents=gross, reduced_ms=now)
            # Retain exact execution units until cash can be proved. Charge the
            # round trip once per intent even with several partial deliveries.
            s["net"] -= p.get("net") or 0
            if gross % UNITS:
                p.update(net=None, overrun=None)
                s["alerts"].append(dict(reason="FRACTIONAL_SETTLEMENT", key=e.key))
            else:
                net = gross // UNITS - 2 * TERMS.fee_cents
                p.update(net=net, overrun=max(0, -net - p["reserve"]))
                s["net"] += net
                s["peak"] = max(s["net"], s["peak"])
                s["win"] |= net > 0
        elif action == "SETTLE":
            _require(
                p["unsettled"]
                and p.get("net") is not None
                and not p["pending"]
                and not p["open"]
                and p.get("reduced_ms") is not None
                and p["reduced_ms"] <= e.at,
                "uncleared position",
            )
            p["unsettled"] = False
        else:
            raise ValueError("unsupported disposition")
        if not (p["pending"] or p["open"] or p["unsettled"]):
            p.update(final=True, reserve=0)

    def _admit(self, s, e, now):
        r, q, native = self.registration, e.quote, e.native
        _require(
            not s["stopped"]
            and not s["win"]
            and not s["conflict"]
            and not any(p["due"] or p["unsettled"] or p["rejected"] and p["pending"] for p in s["intents"].values()),
            "admission locked",
        )
        _require(
            e.at == now
            and r.start <= now < r.start + DAY - 300000
            and not r.rollover - 300000 <= now < r.rollover + 300000
            and type(e.continuous_since) is int
            and r.start <= e.continuous_since <= now - 60000
            and (now < r.rollover or e.continuous_since >= r.rollover + 300000),
            "entry window",
        )
        _require(
            e.amount == UNITS
            and q
            and q.peers_fresh is True
            and q.observed_ms >= r.start
            and q.publication.ms <= now
            and now - q.observed_ms <= 10000
            and q.ask - q.bid <= 10
            and e.side in ("BUY", "SELL"),
            "entry quote",
        )
        _require(
            type(native) is Posting
            and native.parent == e.intent
            and native.tick.ms == now
            and q.publication.visible(native.tick) is True
            and native.action == ("RESERVED" if e.action == "RESERVE" else "OPEN")
            and native.quote_id == q.quote_id
            and not native.reason,
            "missing native decision",
        )
        sign = 1 if e.side == "BUY" else -1
        price = q.ask + TERMS.slip if sign == 1 else q.bid - TERMS.slip
        _require(price == e.price and price > 0, "entry price")
        if e.action == "RESERVE":
            _require(
                e.intent not in s["intents"] and e.pair not in s["attempts"] and len(inventory(s)) < TERMS.slots,
                "attempt or slot limit",
            )
            cutoff = min(r.start + DAY - 300000, r.rollover - 300000 if now < r.rollover else r.start + DAY)
            expiry = min(e.close_ms + 60000, now + 30000, cutoff)
            _require(r.start <= e.close_ms <= q.observed_ms and now + TERMS.latency_ms < expiry, "retest expired")
            s["attempts"].append(e.pair)
            s["intents"][e.intent] = dict(
                pair=e.pair,
                sign=sign,
                pending=UNITS,
                open=0,
                reserve=RESERVE,
                basis=0,
                submitted=now,
                submitted_mono=self._timer() // 1_000_000,
                expiry=expiry,
                stop=price - sign * TERMS.stop,
                opened=0,
                interrupted=0,
                final=False,
                due=False,
                unsettled=False,
                rejected=False,
            )
        else:
            p = s["intents"].get(e.intent)
            _require(
                p
                and p["pair"] == e.pair
                and p["sign"] == sign
                and p["pending"] == UNITS
                and p["submitted"] + TERMS.latency_ms <= q.observed_ms <= now
                and self._remaining(p, now) > 0
                and (q.ask_size if sign == 1 else q.bid_size) >= UNITS,
                "expired or unmatched fill",
            )
            distance = sign * (price - p["stop"])
            risk = distance + TERMS.slip + 2 * TERMS.fee_cents
            _require(distance > q.ask - q.bid + TERMS.slip and risk <= p["reserve"], "risk increase")
            p.update(open=UNITS, pending=0, basis=price * UNITS, reserve=risk, opened=q.observed_ms)
        risk = outstanding(s)
        _require(
            risk <= TERMS.max_risk_cents
            and risk - s["net"] <= TERMS.loss_limit_cents
            and s["peak"] - s["net"] + risk <= TERMS.drawdown_limit_cents,
            "risk limit",
        )

    def verify_shutdown(self, guard, revision, *, boundary, worker_stopped, children_stopped, reconciled_digest):
        with self.store._lock() as db:
            s = self._load(db)
            _require(
                s["stopped"]
                and s["revision"] == revision
                and _natural(boundary)
                and boundary >= s["last_ms"]
                and worker_stopped is True
                and children_stopped is True
                and _digest(s) == reconciled_digest,
                "shutdown unverified",
            )
            new = dict(s, boundary=boundary, revision=revision + 1, last_ms=boundary)
            _require(cancelled_flat(new), "unresolved obligations")
            self.store._save(db, new, lambda: self._owner(s, guard, boundary=boundary))
            return new
