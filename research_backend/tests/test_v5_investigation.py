import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_research_tools_v5 import projected

from research_backend.app.research_agent import Task
from research_backend.app.research_agent.forex import ForexCoordinator
from research_backend.app.research_agent.india import IndiaCoordinator
from research_backend.app.research_agent.ledger import FixtureStore
from research_backend.app.research_tools.forex import Forex
from research_backend.app.research_tools.india import India


def setup(kind=India, cls=IndiaCoordinator, valid=lambda _: True, clock=lambda: 40, store=None):
    row = projected(kind, "get_market_data" if kind is India else "spread")
    r = row.request
    task = Task(
        snapshot=r.snapshot,
        portfolio="portfolio",
        case="entry",
        version=1,
        deadline=52,
        model="fixture",
        references=(r,),
    )
    return cls(task, store or FixtureStore(), valid, clock), kind(r.snapshot, (r,), (row,), valid, clock)


def fixture(model, payload):
    assert model == "fixture"
    p = json.loads(payload)
    if p["phase"] == "planner":
        return json.dumps(dict(request=p["options"])).encode()
    return json.dumps(dict(facts=p["facts"], contrary="recomputed", conclusion="wait")).encode()


@pytest.mark.parametrize("kind,cls", [(India, IndiaCoordinator), (Forex, ForexCoordinator)])
def test_replay_and_model_absence(kind, cls):
    co, cat = setup(kind, cls)
    result = co.investigate(cat, fixture)
    assert result.decision == "wait" and result.calls == 3 and result.reads == 1 and result.citations == ("ref",)
    assert co.investigate(cat, None) == result
    co, cat = setup(kind, cls)
    assert co.investigate(cat, None).decision == "insufficient"


@pytest.mark.parametrize(
    "raw",
    [
        b'{"request":["dispatch"]}',
        b'{"request":["get_market_data","get_market_data"]}',
        b'{"url":"other"}',
        b"1" * 4097,
        b'{"facts":[{"field":"close","tool":"get_market_data","value":1,"reference":"ref"}]}',
    ],
)
def test_unsupported_actions_and_facts(raw):
    co, cat = setup()
    assert co.investigate(cat, lambda *_: raw).decision == "insufficient"


def test_critic_challenges_and_cannot_invent():
    def conflict(model, payload):
        if json.loads(payload)["phase"] == "critic":
            return b'{"contrary":"conflict"}'
        return fixture(model, payload)

    co, cat = setup()
    assert co.investigate(cat, conflict).cause == "conflict"
    co, cat = setup()
    assert (
        co.investigate(cat, lambda *args: fixture(*args).replace(b'"value": 1', b'"value": 2')).cause == "unsupported"
    )


def test_withdrawal_after_enqueue():
    valid = [True]
    store = FixtureStore()
    co, cat = setup(valid=lambda _: valid[0], store=store)
    assert co.investigate(cat, fixture).decision == "wait"
    valid[0] = False
    assert co.current() is None
    valid[0] = True
    assert co.current() is None
    with store.transaction(co.task.key) as row:
        assert "outbox" not in row and row["correction"] == co.task.key and row["result"]["decision"] == "wait"


def test_crash_before_critic_does_not_refresh_budget():
    store = FixtureStore()
    co, cat = setup(store=store)

    def crash(model, payload):
        if json.loads(payload)["phase"] == "critic":
            raise KeyboardInterrupt
        return fixture(model, payload)

    with pytest.raises(KeyboardInterrupt):
        co.investigate(cat, crash)
    restarted, cat = setup(store=store)
    assert restarted.investigate(cat, lambda *_: pytest.fail("Budget reset")) is None
    with store.transaction(co.task.key) as row:
        assert row["reads"] == 1 and row["calls"] == 2 and "outbox" not in row
        attempt = row["attempt"]
    with pytest.raises(PermissionError):
        restarted.reconcile(lambda *_: False)
    assert restarted.current() is None
    result = restarted.reconcile(lambda task, worker: task == co.task and worker == attempt)
    assert result.decision == "insufficient" and result.cause == "interrupted"
    assert restarted.investigate(cat, lambda *_: pytest.fail("unexpected inference")) == result
    with store.transaction(co.task.key) as row:
        assert row["reads"] == 1 and row["calls"] == 2 and "outbox" not in row


def test_expiry_during_generation():
    now = [40]
    co, cat = setup(clock=lambda: now[0])

    def delay(model, payload):
        if json.loads(payload)["phase"] == "synthesis":
            now[0] = 50
        return fixture(model, payload)

    assert co.investigate(cat, delay).decision == "expired"
    assert co.current() is None


def test_competing_dispositions_do_not_split():
    co, _ = setup()

    for phase in ("planner", "read", "critic", "synthesis"):
        assert co._reserve(phase)

    def contender(decision):
        try:
            return co._finish(decision, "verified", ("ref",))
        except PermissionError:
            return None

    with ThreadPoolExecutor(2) as pool:
        choices = list(pool.map(contender, ("reject", "wait")))
    assert [co.current()] == [c for c in choices if c]


def test_metrics_are_local_and_absence_never_invokes_inference():
    co, cat = setup()
    co.investigate(cat, None)
    values = co.metrics.snapshot("INDIA")["counts"]
    assert values["missing_providers"] == 1 and values["model_requests"] == 0
    co, cat = setup(Forex, ForexCoordinator)
    co.investigate(cat, fixture)
    stats = co.metrics.snapshot("FX")
    assert stats["counts"]["model_requests"] == 3 and stats["latency"]["reader"]["samples"] == 1
    with pytest.raises(PermissionError):
        co.metrics.snapshot("INDIA")


@pytest.mark.parametrize("kind,cls", [(India, IndiaCoordinator), (Forex, ForexCoordinator)])
def test_decision_time_never_sees_resolved_outcomes(kind, cls):
    co, _ = setup(kind, cls)
    for tool in kind.resolved:
        changed = co.task.model_copy(update={"references": (projected(kind, tool).request,)})
        with pytest.raises(PermissionError):
            cls(changed, FixtureStore(), lambda _: True, lambda: 40)
