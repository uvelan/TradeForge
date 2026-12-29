"""Synthetic, single-instrument evidence. No runtime ledger or service dependencies."""
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256

import pytest

from research_backend.app.replay.clock import (
    Access,
    Delivery,
    Lane,
    Order,
    Quote,
    Request,
    Tick,
    Uncertainty,
    entry,
    order_lanes,
    reserve,
)


def _digest(price=105, clock=1, peer="v1", permission="grant"):
    return sha256(repr((price, clock, peer, permission)).encode()).hexdigest()


REQUEST = Request("review", _digest(), b"canonical", "m1", "p1", "base", "policy", "v1", "day", "grant",
                  0, 5, 8, 1, 10, 60_000, False)
ACCESS = Access("day", 0, 90_000, True, True, "grant", 0, 90_000, 90_000, True, True, 10_000)
ORDER = Order(Tick(45_000, 1), "day", "grant", "BUY", 1000, ACCESS.cutoff_ms)
VOTE = Delivery("review", "base", "grant", 9604, Tick(9650, 1), Tick(9700, 2), "PASS")


def _quote(ms=9800, seq=1, name="q"):
    return Quote(name, ms, ms, Tick(ms, seq), 100, 105, 1000, 1000, True)


def _reserve(ms=9800, delivery=VOTE, access=ACCESS, quote=None, request=REQUEST, touch=True, **kwargs):
    return reserve(request, delivery, quote or _quote(ms), Tick(ms, 2), access, snapshot_digest=_digest(),
                   touch=touch, **kwargs)


def _entry(at, quotes=None, order=ORDER, access=ACCESS, complete=True):
    return entry(order, (_quote(at),) if quotes is None else quotes, Tick(at, 3), access, complete=complete)


def test_visibility_is_consumer_specific_and_missing_delivery_is_not_zero():
    observed = (("receipt", -8),)
    assert _reserve().status == "PROVEN"
    late = replace(VOTE, first_visible=Tick(10_100, 4))
    assert _reserve(delivery=late).reason == "NOT_DELIVERED_YET"
    assert _reserve(10_100, late, touch=False).reason == "NO_TOUCH"
    for absent in (None, replace(VOTE, consumer="other"), replace(VOTE, request_id="other")):
        answer = _reserve(delivery=absent)
        assert answer.status == "UNKNOWN" and answer.net_cents is None
        veto = _reserve(delivery=absent, access=replace(ACCESS, venue_open=False))
        assert veto.reason == "VENUE_CLOSED" and veto.net_cents == 0
    path = Uncertainty(Tick(9800, 2), answer.reason)
    assert path.cash(500) is None and observed == (("receipt", -8),)
    partial = {"cash": b"500"}
    assert path.converge(partial, partial) == path
    full = dict.fromkeys(path.affected, b"common")
    later = path.converge(full, {**full, "drawdown": b"different"})
    assert later.cash(500) == 500 and later.affected == {"drawdown"} and later.first == path.first
    assert later.converge(full, full) is None


@pytest.mark.parametrize("field", ["price", "clock", "peer", "permission"])
def test_unsafe_snapshot_reuse(field):
    different = _digest(**{field: "change"})
    assert _reserve(request=replace(REQUEST, snapshot_digest=different)).reason == "SNAPSHOT_MISMATCH"


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_deadlines_are_independent(delta):
    assert (_reserve(60_000 + delta).status == "PROVEN") == (delta < 0)
    assert _entry(60_000 + delta).status == "PROVEN"
    assert (_entry(75_000 + delta).status == "PROVEN") == (delta < 0)
    assert (_entry(45_250 + delta).status == "PROVEN") == (delta >= 0)
    for field in ("grant_until_ms", "cutoff_ms", "observer_until_ms"):
        access = replace(ACCESS, **{field: 50_000})
        if field != "cutoff_ms":
            assert (_reserve(50_000 + delta, access=access).status == "PROVEN") == (delta < 0)
        assert (_entry(50_000 + delta, access=access).status == "PROVEN") == (delta < 0)
    short = replace(ORDER, cutoff_ms=49_000)
    assert (_entry(49_000 + delta, order=short).status == "PROVEN") == (delta < 0)
    assert (_entry(56_000 + delta, (_quote(46_000),)).status == "PROVEN") == (delta <= 0)
    for strict in (False, True):
        quote = _quote(9604 + delta)
        allowed = _reserve(quote=quote, request=replace(REQUEST, strict_after=strict))
        assert (allowed.status == "PROVEN") == (delta >= int(strict))


@pytest.mark.parametrize(("now", "reason"), [(49_749, "ELIGIBLE"), (49_750, "ENTRY_CUTOFF"),
                                             (49_751, "ENTRY_CUTOFF")])
def test_reservation_must_leave_time_for_entry(now, reason):
    access = replace(ACCESS, cutoff_ms=50_000)
    assert _reserve(now, access=access, latency_ms=250).reason == reason
    assert _reserve(now, access=access, latency_ms=100).status == "PROVEN"
    assert _entry(now, access=access).status == "PROVEN"


def test_missing_and_late_publication_order_cannot_authorize():
    assert _reserve(delivery=replace(VOTE, first_visible=Tick(9800, None))).status == "UNKNOWN"
    assert _reserve(delivery=replace(VOTE, first_visible=Tick(9800, 3))).status == "DENIED"
    assert _reserve(quote=_quote(seq=None)).status == "UNKNOWN"
    assert _reserve(quote=_quote(seq=3)).reason == "QUOTE_NOT_VISIBLE"
    assert _reserve(superseded=True).status == "DENIED"
    assert _reserve(delivery=replace(VOTE, verdict="SKIP")).reason == "SKIP"
    assert _reserve(delivery=replace(VOTE, error="invalid")).reason == "INVALID"


def test_first_quote_or_unknown_without_fallback():
    initial = replace(_quote(45_250, 1, "first"), ask_size=0)
    later = _quote(45_250, 2, "second")
    assert _entry(45_260, (later, initial)).reason == "DEPTH"
    assert _entry(45_260, (later, initial), order=replace(ORDER, side="SELL")).quote_id == "first"
    assert _entry(45_260, (later,), complete=False).status == "UNKNOWN"
    assert _entry(45_260, (later, replace(initial, publication=Tick(45_250, None)))).reason == "QUOTE_ORDER"
    assert _entry(45_260, (replace(later, peers_fresh=None),)).status == "UNKNOWN"
    assert _entry(45_260, (replace(later, peers_fresh=False),)).reason == "STALE_PEERS"
    assert _entry(45_260, ()).reason == "NO_QUOTE"
    assert _entry(45_000, order=replace(ORDER, latency_ms=0)).reason == "LATENCY"


def test_session_rollover_and_action_permissions():
    assert _entry(60_000, access=replace(ACCESS, session="next")).reason == "VENUE_CLOSED"
    assert _entry(60_000, access=replace(ACCESS, permission="new")).reason == "PERMISSION"
    assert _entry(60_000, access=replace(ACCESS, allow_entry=False)).reason == "SCOPE"
    assert _reserve(access=replace(ACCESS, allow_reserve=False)).reason == "SCOPE"
    assert _reserve(access=replace(ACCESS, consent=False)).reason == "PERMISSION"


def test_material_tie_uses_registered_or_known_history_only():
    x, y = Lane("X", "second", Tick(900, 1)), Lane("Y", "first", Tick(900, 2))
    for events in ((x, y), (y, x)):
        assert order_lanes(events, rule="NATIVE_V1") == (x, y)
        assert order_lanes(events, rule="REGISTERED_V1", registered=("first", "second")) == (y, x)
    assert order_lanes((x, replace(y, tick=Tick(900, None))), rule="NATIVE_V1") is None
    assert order_lanes((x, replace(y, tick=x.tick)), rule="NATIVE_V1") is None


def test_bad_event_clocks_and_mutation():
    with pytest.raises(FrozenInstanceError):
        REQUEST.policy = "other"
    for operation in (lambda: Tick(True, 1), lambda: Tick(10, -1), lambda: replace(VOTE, finished_ms=9701),
                      lambda: replace(REQUEST, enqueued_ms=11), lambda: replace(_quote(), received_ms=9801)):
        with pytest.raises(ValueError):
            operation()
