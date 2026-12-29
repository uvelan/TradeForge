"""Exercise real paper transitions with scoped synthetic grants and a disposable native ledger."""
import asyncio
from dataclasses import replace

import pytest

from research_backend.app import db, paper_ledger, paper_runtime, paper_session
from research_backend.app import paper_desk as desk
from research_backend.app.markets import providers, rolling, stream_plan, stream_sources, stream_store
from research_backend.app.markets.contracts import digest
from research_backend.app.paper_authority import ACTIONS, Grant, Guard, Obligation, State
from research_backend.app.paper_budget import Blocked
from research_backend.tests import test_paper_runtime as fixture
from research_backend.tests import test_rolling_capture as capture


@pytest.fixture
def example(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "bridge.db")
    db.initialize()
    for name in ("env", "client", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **k: pytest.fail("Unexpected provider"))
    s = fixture.prepare(monkeypatch)
    s.tick({"AUDUSD": 110060})
    assert fixture.refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick({"AUDUSD": 110035})
    return s


def current(s, age=0, revoked=()):
    cfg = paper_session.latest(desk.FX)["config"]
    ledger = paper_ledger.audit(desk.FX)
    item = s.ids["AUDUSD"]
    holds = tuple(Obligation(item, key, val["remaining"], 0) for key, val in ledger["pending"].items())
    holds += tuple(Obligation(item, key, 0, val["quantity"]) for key, val in ledger["positions"].items())
    return State(desk.FX, cfg["registry_id"], digest(cfg), "a" * 64, next(iter(s.owners.values()))[1],
                 (item,), tuple(Grant(a, 1, 0, s.now + 60000, a in revoked) for a in ACTIONS),
                 holds, s.now - age, True)


def run(s, state, *, latest=None, protection=False):
    guard = Guard(state, latest or (lambda: state), lambda: s.now, protection_only=protection)
    paper_runtime.tick(s.owners, fences={desk.FX: guard})
    return paper_session.latest(desk.FX)["results"][s.ids["AUDUSD"]]


@pytest.mark.parametrize("age", [4999, 5000, 5001])
def test_native_admission_and_pending_health(example, age):
    s = example
    result = run(s, current(s, age))
    if age >= 5000:
        assert result["reason"] == "OBSERVER_UNHEALTHY"
        assert not paper_ledger.audit(desk.FX)["pending"]
        return
    assert result["status"] == "RESERVED"
    s.tick({"AUDUSD": 110035})
    assert run(s, current(s, 5000, ("CANCEL",)))["status"] == "CANCEL_WAIT"
    held = paper_ledger.audit(desk.FX)
    assert held["pending"] and not held["positions"] and held["risk_held"]
    s.tick({"AUDUSD": 110035})
    run(s, current(s))
    final = paper_ledger.audit(desk.FX)
    assert not final["pending"] and not final["positions"] and not final["risk_held"]


def test_rollback_when_reservation_grant_expires_at_commit(example, monkeypatch):
    s = example
    pin = current(s)
    latest = pin
    original = paper_session.Book.record

    def revoke(*args, **kwargs):
        nonlocal latest
        original(*args, **kwargs)
        latest = replace(pin, grants=tuple(replace(g, revoked=g.action == "INCREASE") for g in pin.grants))

    monkeypatch.setattr(paper_session.Book, "record", revoke)
    before = paper_ledger.audit(desk.FX)
    with pytest.raises(Blocked, match="GRANT_REVOKED"):
        run(s, pin, latest=lambda: latest)
    assert before == paper_ledger.audit(desk.FX)


def test_observation_consent_and_reduction_are_independent(example, monkeypatch):
    s = example
    assert run(s, current(s))["status"] == "RESERVED"
    s.tick({"AUDUSD": 110035})
    assert run(s, current(s))["status"] == "OPEN"
    with monkeypatch.context() as patch:
        patch.setattr(paper_runtime.paper_cycle.paper_quotes, "read", lambda *a, **kw: pytest.fail("no consent"))
        assert run(s, current(s, revoked=("OBSERVE",)), protection=True)["status"] == "UNPRICED"
    s.tick()
    assert run(s, current(s, revoked=("REDUCE",)), protection=True)["status"] == "EXIT_WAIT"
    assert paper_ledger.audit(desk.FX)["positions"]
    s.tick()
    assert run(s, current(s, 5001, ("INCREASE",)), protection=True)["status"] == "CLOSED"
    assert len(paper_ledger.audit(desk.FX)["episodes"]) == 1


def test_owner_loss_cannot_post_unprice_and_equal_loss_cannot_close(example):
    s = example
    assert run(s, current(s))["status"] == "RESERVED"
    s.tick({"AUDUSD": 110035})
    assert run(s, current(s))["status"] == "OPEN"
    s.tick({"AUDUSD": 109700})
    pin = current(s)
    before = paper_ledger.audit(desk.FX)
    with pytest.raises(Blocked, match="OWNER_FENCED"):
        run(s, pin, latest=lambda: replace(pin, generation=pin.generation + 1))
    assert paper_ledger.audit(desk.FX) == before
    stopped = replace(pin, first_loss_ms=s.now, stopped=True)
    assert run(s, stopped, protection=True)["status"] == "EXIT_WAIT"
    assert not paper_ledger.audit(desk.FX)["episodes"]
    s.tick({"AUDUSD": 109700})
    assert run(s, stopped, protection=True)["status"] == "CLOSED"


def test_revoked_stream_response_never_publishes(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "bridge.db")
    db.initialize()
    monkeypatch.setattr(providers, "now", lambda: capture.NOW)
    plan = stream_plan.change(capture.start(capture.registration(False)))
    group, = plan["groups"]
    _, items, interval = stream_plan.inspect(plan, group)
    grant = Grant("OBSERVE", 1, 0, capture.NOW + 1000)
    pin = State("book", "session", "policy", "a" * 64, 1, tuple(i["identity"] for i in items), (grant,), ())
    active = pin
    observer = rolling.Observer(observation_guard=Guard(pin, lambda: active, providers.now))
    seen = []

    async def feed(items, cursor, start, *, expected_source, before_read):
        nonlocal active
        await before_read()
        seen.append(expected_source)
        active = replace(pin, grants=())
        yield capture.NOW, [capture.observation(i, capture.NOW, 0) for i in items]

    monkeypatch.setattr(stream_sources, "batches", feed)
    with pytest.raises(rolling.ObservationDenied):
        asyncio.run(observer._observe(plan, group, items, interval))
    assert seen == [pin.source]
    assert not observer.owners
    assert stream_store.status(group["stream_id"])["cursor"] == 0
