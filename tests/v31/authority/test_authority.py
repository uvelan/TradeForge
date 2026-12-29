"""Disposable authority and observation states. No ledger writes or service calls."""
from dataclasses import FrozenInstanceError, replace

import pytest

from research_backend.app.paper_authority import ACTIONS, Grant, Guard, Obligation, State

START = State("book", "session", "policy", "feed", 1, ("A", "B"),
              tuple(Grant(a, 1, 0, 20_000) for a in ACTIONS),
              (Obligation("A", "p", 1000, 0), Obligation("B", "r", 0, 500)), 5000, True)
REQUESTS = {
    "OBSERVE": ("book", "A", None, 0),
    "INCREASE": ("book", "A", "p", 1000),
    "CANCEL": ("book", "A", "p", 1000),
    "REDUCE": ("book", "B", "r", 500),
}


def change(state, action, **values):
    return replace(state, grants=tuple(replace(g, **values) if g.action == action else g for g in state.grants))


@pytest.mark.parametrize(("reservation", "quantity"), [(None, 0), (None, 1000), ("p", 1000)])
def test_increases_require_protection_before_any_position_exists(reservation, quantity):
    pinned = replace(START, inventory=START.inventory[:1] if reservation else ())
    latest = pinned
    guard = Guard(pinned, lambda: latest, lambda: 6000, protection_only=False)
    assert guard("INCREASE", "book", "A", reservation, quantity) is None
    latest = change(pinned, "REDUCE", revoked=True)
    assert guard("INCREASE", "book", "A", reservation, quantity) == "PROTECTION_REQUIRED"
    assert guard.binding is pinned
    with pytest.raises(FrozenInstanceError):
        guard.binding.source = "changed"


@pytest.mark.parametrize("action", ACTIONS)
def test_independent_revocations_without_renewal(action):
    latest = START
    alerts = []
    guard = Guard(START, lambda: latest, lambda: 6000, protection_only=False, alert=alerts.append)
    assert all(guard(a, *args) is None for a, args in REQUESTS.items())
    latest = change(START, action, revoked=True)
    assert guard(action, *REQUESTS[action]) == "GRANT_REVOKED"
    assert alerts[-1].remaining == 500 and alerts[-1].pending == 1000
    for a in ("OBSERVE", "REDUCE", "CANCEL"):
        if a != action:
            assert guard(a, *REQUESTS[a]) is None
    if action in ("REDUCE", "OBSERVE"):
        assert guard("INCREASE", *REQUESTS["INCREASE"]) is not None
    latest = START
    assert guard(action, *REQUESTS[action]) == "GRANT_REVOKED"


@pytest.mark.parametrize(("age", "allowed"), [(4999, True), (5000, False), (5001, False), (-1, False)])
def test_observer_boundary_for_all_increases(age, allowed):
    guard = Guard(START, lambda: START, lambda: 5000 + age, protection_only=False)
    for reservation, units in ((None, 0), (None, 1000), ("p", 1000)):
        assert (guard("INCREASE", "book", "A", reservation, units) is None) == allowed
    assert guard("REDUCE", *REQUESTS["REDUCE"]) is None
    assert guard("CANCEL", *REQUESTS["CANCEL"]) is None


@pytest.mark.parametrize("changes", [dict(health_ms=None), dict(trusted=False), dict(stopped=True),
                                     dict(first_loss_ms=5900)])
def test_stale_untrusted_or_stopped_observer_cannot_authorize_increases(changes):
    latest = replace(START, **changes)
    guard = Guard(START, lambda: latest, lambda: 6000, protection_only=False)
    assert guard("INCREASE", *REQUESTS["INCREASE"]) is not None
    assert guard("REDUCE", *REQUESTS["REDUCE"]) is None
    assert guard("CANCEL", *REQUESTS["CANCEL"]) is None


@pytest.mark.parametrize("now", [19_999, 20_000, 20_001])
def test_protection_restart_never_extends_the_deadline(now):
    successor = replace(START, generation=2, first_loss_ms=10_000)
    guard = Guard(successor, lambda: successor, lambda: now)
    for a in ("OBSERVE", "CANCEL", "REDUCE"):
        assert (guard(a, *REQUESTS[a]) is None) == (now < 20_000)
    for reservation, quantity in ((None, 0), (None, 1000), ("p", 1000)):
        assert guard("INCREASE", "book", "A", reservation, quantity)


def test_callback_rechecks_consent_source_and_generation():
    current = START
    guard = Guard(START, lambda: current, lambda: 6000)
    assert guard.start_read("A", "wrong") is None
    ticket = guard.start_read("A", "feed")
    assert guard.accept(ticket, "feed") and not guard.accept(ticket, "feed")
    ticket = guard.start_read("A", "feed")
    current = change(START, "OBSERVE", revision=2, revoked=True)
    assert not guard.accept(ticket, "feed")
    assert guard.start_read("A", "feed") is None
    current = START
    owner = Guard(START, lambda: current, lambda: 6000)
    ticket = owner.start_read("A", "feed")
    current = replace(START, generation=2)
    successor = Guard(current, lambda: current, lambda: 6000)
    assert not successor.accept(ticket, "feed")
    assert not owner.accept(ticket, "feed")
    assert owner("REDUCE", *REQUESTS["REDUCE"]) == "OWNER_FENCED"
    assert successor("REDUCE", *REQUESTS["REDUCE"]) is None


def test_scoped_remaining_inventory_rechecked_before_each_commit():
    current = START
    guard = Guard(START, lambda: current, lambda: 6000)
    assert guard("CANCEL", "book", "A", "p", 999) == "CANCEL_QUANTITY"
    assert guard("REDUCE", "book", "A", "r", 1) == "INVENTORY_MISMATCH"
    assert guard("REDUCE", "other", "B", "r", 1) == "OUT_OF_SCOPE"
    assert guard("REDUCE", "book", "B", "r", True) == "OUT_OF_SCOPE"
    assert guard("REDUCE", *REQUESTS["REDUCE"]) is None
    current = replace(START, inventory=(Obligation("B", "r", 0, 50), Obligation("A", "new", 0, 50)))
    assert guard("REDUCE", *REQUESTS["REDUCE"]) == "QUANTITY_EXCEEDED"
    assert guard("REDUCE", "book", "B", "r", 50) is None
    assert guard("REDUCE", "book", "A", "new", 50) == "INVENTORY_MISMATCH"
    assert guard("CANCEL", *REQUESTS["CANCEL"]) == "INVENTORY_MISMATCH"


def test_callback_requested_before_feed_loss_is_discarded():
    now = 6000
    current = START
    guard = Guard(START, lambda: current, lambda: now)
    ticket = guard.start_read("A", "feed")
    now = 6100
    current = replace(START, first_loss_ms=6050)
    assert not guard.accept(ticket, "feed")
    fresh = guard.start_read("A", "feed", reconnect=True)
    assert guard.accept(fresh, "feed")


def test_reconnect_is_bounded_and_discarded_on_revocation():
    now = 6000
    current = replace(START, first_loss_ms=5900)
    guard = Guard(current, lambda: current, lambda: now)
    for delay in (250, 500, 1000, 2000, 4000):
        ticket = guard.start_read("A", "feed", reconnect=True)
        assert ticket is not None
        now += delay - 1
        assert guard.start_read("A", "feed", reconnect=True) is None
        now += 1
    assert guard.start_read("A", "feed", reconnect=True) is None
    current = change(current, "OBSERVE", revoked=True)
    assert not guard.accept(ticket, "feed")
    assert guard.receipts[-1].first_loss_ms == 5900


@pytest.mark.parametrize("updates", [dict(session="other"), dict(policy="other"), dict(source="other"),
                                     dict(generation=2), dict(reconciled=False)])
def test_changed_binding_fences_old_writer(updates):
    current = replace(START, **updates)
    guard = Guard(START, lambda: current, lambda: 6000)
    assert all(guard(a, *args) for a, args in REQUESTS.items())


def test_owner_check_independent_of_grants_and_latches_loss():
    latest = replace(START, grants=())
    now = 6000
    guard = Guard(START, lambda: latest, lambda: now)
    assert guard.owner_valid() and guard.loss_ms is None
    assert guard("OBSERVE", *REQUESTS["OBSERVE"]) == "GRANT_REVOKED"
    latest = replace(latest, first_loss_ms=5900)
    assert guard.owner_valid() and guard.loss_ms == 5900
    latest = START
    assert guard.owner_valid() and guard.loss_ms == 5900
    now -= 1
    assert not guard.owner_valid()
    now += 2
    assert not guard.owner_valid()


@pytest.mark.parametrize("updates", [dict(reconciled=False), dict(session="other"), dict(generation=2)])
def test_owner_rechecks_latest_snapshot(updates):
    current = START
    guard = Guard(START, lambda: current, lambda: 6000)
    assert guard.owner_valid()
    current = replace(START, **updates)
    assert not guard.owner_valid()
    assert not Guard(START, lambda: None, lambda: 6000).owner_valid()


@pytest.mark.parametrize(("observed", "received", "now", "reason"), [
    (110, 111, 112, "PRE_LOSS_QUOTE"), (109, 111, 112, "PRE_LOSS_QUOTE"),
    (111, 112, 116, None), (111, 112, 500, "STALE_QUOTE"), (111, 110, 112, "INVALID_QUOTE_CLOCK"),
    (111, 113, 112, "INVALID_QUOTE_CLOCK"), (True, 111, 112, "INVALID_QUOTE_CLOCK"),
])
def test_commit_quote_uses_one_latest_snapshot_and_clock(observed, received, now, reason):
    states = iter([replace(START, first_loss_ms=110)])
    times = iter([now])
    guard = Guard(START, lambda: next(states), lambda: next(times))
    assert guard.authorize_quote("REDUCE", *REQUESTS["REDUCE"], observed, received, 5) == reason
    assert guard.loss_ms == 110 and guard.receipts[-1].reason == reason
    assert len(guard.receipts) == 1


def test_later_gap_does_not_reopen_earlier_quotes_or_erase_first_loss():
    current = replace(START, first_loss_ms=100)
    guard = Guard(current, lambda: current, lambda: 112)
    current = replace(current, first_loss_ms=110)
    assert guard.authorize_quote("REDUCE", *REQUESTS["REDUCE"], 110, 111, 5) == "PRE_LOSS_QUOTE"
    assert guard.loss_ms == 110 and guard.receipts[-1].first_loss_ms == 100


@pytest.mark.parametrize("action", ["INCREASE", "REDUCE"])
def test_quote_requires_active_observation_at_receive_and_commit(action):
    pinned = change(START, "OBSERVE", effective_ms=5900, expiry_ms=6000)
    latest = pinned
    now = 5999
    guard = Guard(pinned, lambda: latest, lambda: now, protection_only=False)
    assert guard.authorize_quote(action, *REQUESTS[action], 5898, 5899, 500) == "OBSERVATION_REQUIRED"
    assert guard.authorize_quote(action, *REQUESTS[action], 5900, 5901, 500) is None
    now = 6000
    assert guard.authorize_quote(action, *REQUESTS[action], 5900, 5901, 500) == "OBSERVATION_REQUIRED"
    latest = replace(pinned, grants=tuple(g for g in pinned.grants if g.action != "OBSERVE"))
    assert guard.authorize_quote(action, *REQUESTS[action], 5999, 6000, 500) == "OBSERVATION_REQUIRED"


def test_unavailable_authority_is_sanitized():
    def missing():
        raise OSError("private-string")

    guard = Guard(START, missing, lambda: 6000)
    assert guard("REDUCE", *REQUESTS["REDUCE"]) == "AUTHORITY_UNAVAILABLE"
    assert "private-string" not in repr(guard.receipts)
    with pytest.raises(ValueError):
        replace(START, grants=START.grants*2)
    with pytest.raises(ValueError):
        replace(START, inventory=START.inventory*2)
