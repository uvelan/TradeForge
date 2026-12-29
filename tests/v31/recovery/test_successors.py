"""A stopped, protection-only writer must reconcile under a newly authorized generation."""
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from research_backend.app.paper_authority import Grant, Guard, Obligation, State
from research_backend.app.paper_recovery import Close, Position, Quote, RecoveryError, Store


@pytest.mark.parametrize("kind", ["file", "sqlite"])
def test_pinned_inventory_survives_owner_loss_and_expired_reductions(kind, tmp_path):
    alerts = tmp_path / "incidents"
    store = Store(tmp_path / "ledger", kind, incidents=alerts)
    positions = tuple(Position(f"r{i}", f"pair{i % 4}", "BUY" if i % 2 else "SELL", 1000, 80) for i in range(12))
    store.create("feed", "fx", positions, 100)
    now = 115

    def scope(gen, inventory, expiry):
        grants = (Grant("OBSERVE", gen, 100, 200), Grant("REDUCE", gen, 100, expiry))
        obligations = tuple(Obligation(p.instrument, p.reservation, 0, p.quantity) for p in inventory)
        return State("fx", "day", "v1", "feed", gen, tuple(sorted({p.instrument for p in inventory})),
                     grants, obligations, stopped=True, first_loss_ms=100)

    def settle(index, guard, crash=None):
        p = positions[index]
        head = store.read()
        generation = head["generation"]
        q = Quote("feed", p.instrument, generation, now-2, now-1, 900, 905, 1000, 1000)
        cmd = Close(f"exit{index}", p.reservation, p.quantity, q)
        return store.settle(cmd, generation=generation, revision=head["revision"], now_ms=now,
                            max_age_ms=5, guard=guard, fault=crash)

    def crash(stage):
        if stage == "after_commit":
            raise OSError("simulated lost receipt")

    first = scope(1, positions, 120)
    stale = Guard(first, lambda: first, lambda: now)
    with pytest.raises(OSError, match="lost receipt"):
        settle(0, stale, crash)
    old = store.read()
    assert len(old["receipts"]) == 1 and len(old["positions"]) == 11
    barrier = Barrier(2)

    def race(_):
        other = Store(store.path, kind)
        barrier.wait(timeout=10)
        try:
            return other.claim(1, old["revision"])
        except RecoveryError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, = [w for w in pool.map(race, range(2)) if w]
    assert winner["generation"] == 2 and winner["stopped"]
    with pytest.raises(RecoveryError):
        settle(1, stale)
    pin = scope(2, positions[1:], 120)
    guard = Guard(pin, lambda: pin, lambda: now)
    assert guard("INCREASE", "fx", "pair1", None, 0)
    assert settle(1, guard)["price"] == 900
    now = 119

    def expire(stage):
        nonlocal now
        if stage == "before_commit":
            now = 120

    with pytest.raises(RecoveryError, match="GRANT_TIME"):
        settle(2, guard, expire)
    assert len(store.read()["positions"]) == 10
    incident = json.loads(alerts.read_text().splitlines()[-1])
    assert incident["loss_ms"] == 100 and sum(incident["remaining"].values()) == 10000
    for delta in (0, 1):
        now = 120 + delta
        with pytest.raises(RecoveryError, match="GRANT_TIME"):
            settle(2, Guard(pin, lambda: pin, lambda at=now: at))
    # New explicit authorization after reconciling the remaining native obligations.
    fresh = scope(2, positions[2:], 180)
    fresh = replace(fresh, grants=tuple(replace(g, revision=3, effective_ms=121) for g in fresh.grants))
    guard = Guard(fresh, lambda: fresh, lambda: now)
    now = 125
    for index in range(2, 12):
        receipt = settle(index, guard)
        assert settle(index, guard) == receipt
    final = store.read()
    assert not final["positions"] and final["stopped"]
    assert len(final["receipts"]) == len(final["outbox"]) == 12
    assert {r["reservation"] for r in final["receipts"].values()} == {p.reservation for p in positions}


@pytest.mark.parametrize("kind", ["file", "sqlite"])
@pytest.mark.parametrize("fault", ["observe", "loss", "stale"])
def test_guard_checks_the_quote_at_commit(kind, fault, tmp_path):
    store = Store(tmp_path / "ledger", kind)
    before = store.create("feed", "fx", (Position("r", "X", "SELL", 1000, 80),), 100)
    grants = (Grant("OBSERVE", 1, 0, 110 if fault == "observe" else 999), Grant("REDUCE", 1, 0, 999))
    pin = State("fx", "day", "v1", "feed", 1, ("X",), grants, (Obligation("X", "r", 0, 1000),))
    active = pin
    now = 115
    guard = Guard(pin, lambda: active, lambda: now)
    command = Close("exit", "r", 1000, Quote("feed", "X", 1, 110, 111, 900, 905, 1000, 1000))

    def change(stage):
        nonlocal now, active
        if stage == "before_commit":
            if fault == "stale":
                now = 500
            elif fault == "loss":
                active = replace(pin, first_loss_ms=110)

    with pytest.raises(RecoveryError):
        store.settle(command, generation=1, revision=1, now_ms=115, max_age_ms=5, guard=guard, fault=change)
    assert store.read() == before
    assert json.loads(store.incidents.read_text().splitlines()[-1])["remaining"] == {"r": 1000}
