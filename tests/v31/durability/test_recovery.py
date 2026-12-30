"""Stopped synthetic obligations only. Each restart opens new durable handles."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Barrier
from types import SimpleNamespace

import pytest

from research_backend.app.paper_recovery import Close, Position, Projection, Quote, RecoveryError, Store, incident

INVENTORY = tuple(Position(f"r{i}", f"X{i}", "BUY" if i % 2 == 0 else "SELL", 3, 90) for i in range(12))


@pytest.fixture(params=["sqlite", "file"])
def store(request, tmp_path):
    result = Store(tmp_path / "ledger", request.param, incidents=tmp_path / "alerts")
    result.create("source", "book", INVENTORY, 100)
    return result


def command(i=0, generation=1):
    p = INVENTORY[i]
    quote = Quote("source", p.instrument, generation, 110, 111, 900, 905, 3, 3)
    return Close(f"id{i}", p.reservation, p.quantity, quote)


def allow(action, pool, instrument, reservation, quantity):
    assert action == "REDUCE" and pool == "book"
    assert instrument == "X" + reservation[1:] and quantity == 3


def settle(store, cmd, **options):
    state = store.read()
    kwargs = dict(generation=state["generation"], revision=state["revision"], now_ms=115, max_age_ms=5, guard=allow)
    return store.settle(cmd, **{**kwargs, **options})


class Crash(Exception):
    pass


def fail(stage):
    def interrupt(current):
        if stage == current:
            raise Crash

    return interrupt


@pytest.mark.parametrize("stage", ["before_commit", "after_commit"])
def test_crash_and_exclusive_successor_race(store, stage):
    with pytest.raises(Crash):
        settle(store, command(), fault=fail(stage))
    state = store.read()
    committed = stage == "after_commit"
    assert len(state["positions"]) == 12 - int(committed)
    barrier = Barrier(2)

    def contender(_):
        successor = Store(store.path, store.kind)
        barrier.wait(timeout=5)
        try:
            return successor.claim(1, state["revision"])
        except RecoveryError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        claims = list(workers.map(contender, range(2)))
    (winner,) = [s for s in claims if s]
    assert winner["generation"] == 2 and winner["stopped"]
    with pytest.raises(RecoveryError, match="generation"):
        settle(store, command(1), generation=1)
    with pytest.raises(RecoveryError, match="unbound"):
        settle(store, command(1))
    for i in range(12):
        cmd = command(i, 1 if committed and i == 0 else 2)
        receipt = settle(store, cmd)
        assert receipt["price"] == (905 if i % 2 else 900)
        assert receipt["side"] == ("BUY" if i % 2 else "SELL")
        assert receipt["observed_ms"] == 110 and receipt["received_ms"] == 111 and receipt["posted_ms"] == 115
        assert settle(store, cmd, guard=None) == receipt
    final = store.read()
    assert not final["positions"] and final["stopped"]
    assert len(final["receipts"]) == len(final["outbox"]) == 12
    assert [row["sequence"] for row in final["outbox"]] == list(range(1, 13))


@pytest.mark.parametrize(
    "change",
    [
        dict(observed_ms=100),
        dict(observed_ms=109),
        dict(observed_ms=112),
        dict(received_ms=116),
        dict(source="other"),
        dict(instrument="unknown"),
        dict(generation=2),
        dict(bid_size=2),
        dict(ask=890),
        dict(observed_ms=None),
        dict(ask_size=True),
    ],
)
def test_invalid_quotes_never_reduce(store, change):
    original = store.read()
    cmd = command()
    with pytest.raises(RecoveryError):
        settle(store, replace(cmd, quote=replace(cmd.quote, **change)))
    assert store.read() == original
    assert json.loads(store.incidents.read_bytes())["remaining"]["r0"] == 3


def test_previous_mark_and_short_depth(store, tmp_path):
    other = Store(tmp_path / "previous", store.kind)
    other.create("source", "book", (replace(INVENTORY[1], previous_ms=110),), 100)
    with pytest.raises(RecoveryError, match="quote"):
        settle(other, command(1))
    cmd = command(1)
    with pytest.raises(RecoveryError, match="depth"):
        settle(store, replace(cmd, quote=replace(cmd.quote, ask_size=2)))
    with pytest.raises(RecoveryError, match="quantity"):
        settle(store, replace(cmd, quantity=2))


def test_revocation_during_commit_and_independent_alert(store, tmp_path):
    authorized = True

    def guard(*args):
        allow(*args)
        return None if authorized else "EXPIRED"

    def expire(stage):
        nonlocal authorized
        if stage == "before_commit":
            authorized = False

    settle(store, command())
    verified = store.read()
    with pytest.raises(RecoveryError, match="EXPIRED"):
        settle(store, command(1), guard=guard, fault=expire)
    assert store.read() == verified
    alert = json.loads(store.incidents.read_bytes())
    assert alert["last_authorized_ms"] == 115 and alert["oldest_request_ms"] == 100
    assert len(alert["remaining"]) == 11 and alert["generation"] == 1
    # No primary-store access needed if its volume goes away.
    incident(tmp_path / "outage", verified, "OFFLINE", 116)
    assert json.loads((tmp_path / "outage").read_bytes())["remaining"] == alert["remaining"]


@pytest.mark.parametrize("stage", ["before_publish", "after_publish", "before_ack", "after_ack"])
def test_delivery_crashes_and_repeated_ack(store, tmp_path, stage):
    receipt = settle(store, command())
    projection = Projection(tmp_path / "inbox")
    with pytest.raises(Crash):
        store.deliver(projection, generation=1, revision=2, fault=fail(stage))
    reopened = Store(store.path, store.kind)
    state = reopened.read()
    assert state["cursor"] == int(stage == "after_ack")
    assert reopened.deliver(projection, generation=1, revision=state["revision"]) == (stage != "after_ack")
    with pytest.raises(RecoveryError, match="stale revision"):
        reopened.deliver(projection, generation=1, revision=2)
    assert reopened.read()["cursor"] == 1
    assert not projection.publish(receipt)
    with closing(sqlite3.connect(projection.path)) as db:
        assert db.execute("SELECT count(*) FROM events").fetchone() == (1,)
    with pytest.raises(RecoveryError, match="conflict"):
        projection.publish({**receipt, "price": 450})
    with pytest.raises(RecoveryError, match="gap"):
        projection.publish({**receipt, "event_id": "x", "sequence": 3})


def test_mixed_restore_and_conflicting_command_fence(store, tmp_path):
    first = settle(store, command())
    old, manifest = store.backup()
    store.deliver(Projection(tmp_path / "inbox"), generation=1, revision=2)
    payload, latest = store.backup()
    backup = Store(tmp_path / "restored", store.kind)
    with pytest.raises(RecoveryError):
        backup.restore(payload, manifest)
    with pytest.raises(RecoveryError):
        backup.restore(old, latest)
    assert backup.restore(payload, latest) == store.read()
    assert settle(backup, command()) == first
    with pytest.raises(RecoveryError, match="conflicting"):
        settle(backup, replace(command(1), command_id="id0"))
    with pytest.raises(RecoveryError, match="stopped"):
        settle(backup, command(1))
    assert len(backup.read()["positions"]) == 11


def test_projection_parity_and_prefix_rebuild(store, tmp_path):
    receipt = settle(store, command())
    projection = Projection(tmp_path / "events")
    assert store.deliver(projection, generation=1, revision=2)
    state = store.read()
    missing = Projection(tmp_path / "missing")
    with pytest.raises(RecoveryError, match="cursor"):
        store.deliver(missing, generation=1, revision=3)
    mixed = Projection(tmp_path / "mixed")
    mixed.publish({**receipt, "price": 1})
    with pytest.raises(RecoveryError, match="content"):
        store.deliver(mixed, generation=1, revision=3)
    missing.rebuild(state)
    assert not store.deliver(missing, generation=1, revision=3)
    assert state == store.read()


class PinnedGuard:
    """Even a permissive callback cannot overrule the durable ledger's ownership."""

    def __init__(self, source="source", generation=1, first_loss_ms=None, pool="book"):
        self.binding = SimpleNamespace(source=source, generation=generation, first_loss_ms=first_loss_ms, pool=pool)

    def __call__(self, *args):
        raise AssertionError("a bound guard must check quote authority")

    def authorize_quote(self, action, pool, instrument, reservation, quantity, observed, received, max_age):
        allow(action, pool, instrument, reservation, quantity)
        assert (observed, received, max_age) == (110, 111, 5)
        if self.now_ms - observed > max_age:
            return "STALE"
        if self.now_ms >= self.observe_until:
            return "OBSERVE_EXPIRED"
        if self.latest_loss is not None and observed <= self.latest_loss:
            return "OBSERVATION_BEFORE_LOSS"
        return None

    now_ms = 115
    observe_until = 120
    latest_loss = None


@pytest.mark.parametrize(
    "changes",
    [
        dict(source="another"),
        dict(pool="another"),
        dict(generation=2),
        dict(generation=True),
        dict(first_loss_ms=110),
        dict(first_loss_ms=111),
    ],
)
def test_guard_binding_at_commit_preserves_checkpoint(store, changes):
    before = store.backup()
    guard = PinnedGuard()

    def switch_binding(stage):
        assert stage == "before_commit"
        guard.binding = PinnedGuard(**changes).binding

    with pytest.raises(RecoveryError, match="authority"):
        settle(store, command(), guard=guard, fault=switch_binding)
    assert store.backup() == before
    assert json.loads(store.incidents.read_bytes())["remaining"]["r0"] == 3
    assert settle(store, command(), guard=PinnedGuard(first_loss_ms=109))["price"] == 900


def test_restored_successor_rejects_old_guard_even_with_fresh_command(store, tmp_path):
    restored = Store(tmp_path / "successor", store.kind)
    restored.restore(*store.backup())
    successor = restored.claim(1, 1)
    with pytest.raises(RecoveryError, match="authority binding"):
        settle(restored, command(generation=2), guard=PinnedGuard())
    assert restored.read() == successor
    settle(restored, command(generation=2), guard=PinnedGuard(generation=2))
    assert len(restored.read()["positions"]) == 11


@pytest.mark.parametrize(
    ("attribute", "value", "reason"),
    [
        ("now_ms", 116, "STALE"),
        ("observe_until", 115, "OBSERVE_EXPIRED"),
        ("latest_loss", 110, "OBSERVATION_BEFORE_LOSS"),
        ("authorize_quote", None, "missing quote authorization"),
        ("binding", None, "authority binding mismatch"),
    ],
)
def test_quote_authorization_revoked_immediately_before_commit(store, attribute, value, reason):
    guard = PinnedGuard()
    before = store.backup()

    def revoke(stage):
        assert stage == "before_commit"
        setattr(guard, attribute, value)

    with pytest.raises(RecoveryError, match=reason):
        settle(store, command(), guard=guard, fault=revoke)
    assert store.backup() == before
    assert json.loads(store.incidents.read_bytes())["remaining"]["r0"] == 3
