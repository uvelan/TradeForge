"""Synthetic computation only. No external inputs or server threads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import repeat
import json
import random
from threading import Barrier, Event, Lock
from time import monotonic, sleep

import pytest

from research_backend.app.evaluation_pool import Pool, Task


def statuses(out):
    return {k: v["status"] for k, v in out.items()}


def test_per_run_deduplication_and_private_dependency_copies():
    source = {"prices": [1, 2]}
    calls = []
    def feature(inputs):
        assert inputs == {}
        calls.append(1)
        return source
    def mutate(inputs):
        inputs["feature"]["prices"].append(3)
        return inputs["feature"]
    nodes = [
        Task("feature", (), feature), Task("feature", (), feature, priority=2),
        Task("changed", ("feature",), mutate),
        Task("untouched", ("feature",), lambda d: d["feature"]),
        Task("decision", ("changed", "untouched"), lambda d: d)]
    with closing(Pool()) as pool:
        first = pool.evaluate(reversed(nodes), 3000)
        assert list(first) == sorted(first)
        assert first["decision"] == {"status":"OK", "value":{
            "changed":{"prices":[1, 2, 3]}, "untouched":{"prices":[1, 2]}}}
        first["untouched"]["value"]["prices"].clear()
        source["prices"].append(4)
        assert first["feature"]["value"] == {"prices":[1, 2]}
        assert first["decision"]["value"]["untouched"]["prices"] == [1, 2]
        next_run = pool.evaluate(nodes, 3000)
        assert next_run["changed"]["value"]["prices"] == [1, 2, 4, 3]
    assert calls == [1, 1]


def test_cycles_missing_dependencies_and_invalid_nodes_are_isolated():
    calls = []
    def blocked(_):
        calls.append("unexpected")
    graph = [
        Task("a", ("b",), blocked), Task("b", ("a", "c"), blocked), Task("c", ("b",), blocked),
        Task("self", ("self",), blocked), Task("downstream", ("a", "independent"), blocked),
        Task("missing", ("unavailable",), blocked), Task("nested", ("missing",), blocked),
        Task("invalid", ("a", "a"), blocked), Task("another", ("invalid",), blocked),
        Task("dup", (), blocked), Task("dup", (), lambda _: "different logic"),
        Task("each", (), blocked), Task("each", ("missing",), blocked),
        Task("bad_run", (), None), Task("bad_deps", [], blocked), Task("bad_rank", (), blocked, True),
        Task("independent", (), lambda _: 0)]
    with closing(Pool()) as pool:
        output = pool.evaluate(graph)
        assert output == pool.evaluate(reversed(graph))
    assert calls == []
    assert statuses(output) == {
        "a":"CYCLE", "b":"CYCLE", "c":"CYCLE", "self":"CYCLE",
        "downstream":"DEPENDENCY_FAILED", "missing":"MISSING_DEPENDENCY", "nested":"DEPENDENCY_FAILED",
        "invalid":"INVALID_TASK", "another":"DEPENDENCY_FAILED", "dup":"INVALID_TASK", "each":"INVALID_TASK",
        "bad_run":"INVALID_TASK", "bad_deps":"INVALID_TASK", "bad_rank":"INVALID_TASK", "independent":"OK"}


def test_worker_survives_opaque_faults_and_rejects_non_json_values():
    def boom(_):
        raise RuntimeError("sensitive broker detail")
    def abort(_):
        raise SystemExit("sensitive broker detail")
    cycle = []
    cycle.append(cycle)
    bad = [object(), {1:"bad"}, float("inf"), float("nan"), (1, 2), {"x":{1}}, cycle]
    nodes = [Task(str(i), (), lambda _, x=x: x) for i, x in enumerate(bad)]
    nodes += [Task("exception", (), boom), Task("abort", (), abort),
              Task("blocked", ("exception",), lambda _: "sensitive broker detail"),
              Task("null", (), lambda _: None)]
    with closing(Pool(workers=1)) as pool:
        out = pool.evaluate(nodes, 3000)
        assert pool.evaluate([Task("valid", (), lambda _: True)])["valid"]["value"] is True
    assert all(out[str(i)] == {"status":"INVALID_RESULT", "value":None} for i in range(len(bad)))
    assert out["null"] == {"status":"OK", "value":None}
    assert out["blocked"]["status"] == "DEPENDENCY_FAILED"
    assert out["exception"]["status"] == out["abort"]["status"] == "ERROR"
    assert "sensitive" not in json.dumps(out, allow_nan=False)


def test_priority_inherits_prerequisites_and_small_capacity_runs_in_waves():
    ran = []
    def record(key):
        def run(inputs):
            ran.append(key)
            return len(inputs)
        return run
    nodes = [Task("research", (), record("research"), 1),
             Task("live", ("quote",), record("live"), 100),
             Task("quote", (), record("quote"))]
    with closing(Pool(workers=1, capacity=1)) as pool:
        out = pool.evaluate(nodes, 3000)
        assert ran == ["quote", "live", "research"]
        assert set(statuses(out).values()) == {"OK"}
        deep = [Task(str(i), (str(i-1),) if i else (), lambda d: sum(d.values())+1) for i in range(1200)]
        assert pool.evaluate(reversed(deep), 10000)["1199"] == {"status":"OK", "value":1200}


def test_priority_rechecks_ready_dependencies_when_slot_released_mid_submission(monkeypatch):
    ran = []
    tasks = [Task("research", (), lambda _: ran.append("research"), 1),
             Task("live", ("quote",), lambda _: ran.append("live"), 100),
             Task("quote", (), lambda _: ran.append("quote"))]
    with closing(Pool(workers=1, capacity=1)) as pool:
        submit = pool._submit

        def finish_quote_first(batch, task, priority, inputs):
            accepted = submit(batch, task, priority, inputs)
            if task.key == "quote":
                # Release the condition until the worker has freed its slot and
                # posted the result, before the caller tries the next ready task.
                assert pool._wake.wait_for(lambda: batch.completed, timeout=3)
            return accepted

        monkeypatch.setattr(pool, "_submit", finish_quote_first)
        out = pool.evaluate(tasks, 5000)
    assert ran == ["quote", "live", "research"]
    assert set(statuses(out).values()) == {"OK"}


def test_two_workers_random_completion_and_declaration_order_preserve_values():
    rng = random.Random(17)
    barrier = Barrier(2, timeout=3)
    def both(_):
        barrier.wait()
        return True
    with closing(Pool()) as pool:
        assert statuses(pool.evaluate([Task(k, (), both) for k in ("a","b")], 5000)) == {"a":"OK","b":"OK"}
        expected = None
        for _ in range(8):
            def jitter(i, seconds):
                def run(_):
                    sleep(seconds)
                    return i
                return run
            keys = tuple(f"v{i}" for i in range(8))
            graph = [Task(k, (), jitter(i, rng.random()/1000)) for i, k in enumerate(keys)]
            graph.append(Task("combined", keys, lambda d: list(d.values())))
            rng.shuffle(graph)
            out = pool.evaluate(graph, 3000)
            assert out["combined"]["value"] == list(range(8))
            encoded = json.dumps(out)
            assert expected is None or encoded == expected
            expected = encoded


def test_competing_runs_share_capacity_and_risk_can_replace_only_queued_research():
    entered, release = Event(), Event()
    calls = []
    def slow(_):
        entered.set()
        release.wait(5)
        return 1
    with closing(Pool(workers=1, capacity=2)) as pool, ThreadPoolExecutor(2) as callers:
        first = callers.submit(pool.evaluate, [Task("busy", (), slow, 1),
                              Task("research", (), lambda _: calls.append("unwanted"))], 8000)
        try:
            assert entered.wait(3)
            with pool._wake:
                assert pool._wake.wait_for(lambda: len(pool._queue) == 1, 3)
            competing = pool.evaluate([Task("next", (), slow)], 1000)
            assert statuses(competing) == {"next":"OVERLOADED"}
            second = callers.submit(pool.evaluate, [Task("risk", (), lambda _: 2, 10)], 8000)
            with pool._wake:
                assert pool._wake.wait_for(lambda: any(j.task.key == "risk" for j in pool._queue), 3)
        finally:
            release.set()
        assert statuses(first.result(3)) == {"busy":"OK", "research":"OVERLOADED"}
        assert second.result(3)["risk"]["value"] == 2
        assert calls == []


def test_timeouts_retract_waiting_work_without_replacing_a_stuck_worker():
    entered, release = Event(), Event()
    calls = []
    def stuck(_):
        entered.set()
        release.wait(5)
        return "late value"
    with closing(Pool(workers=1, capacity=2)) as pool, ThreadPoolExecutor(1) as caller:
        slow = [Task("slow", (), stuck), Task("dependent", ("slow",), lambda _: calls.append(1))]
        run = caller.submit(pool.evaluate, slow, 300)
        try:
            assert entered.wait(2)
            out = run.result(2)
            assert statuses(out) == {"slow":"TIMEOUT", "dependent":"TIMEOUT"}
            assert all(v["value"] is None for v in out.values())
            for _ in range(10):
                reply = pool.evaluate([Task("queued", (), lambda _: calls.append(2))], 3)
                assert statuses(reply) == {"queued":"TIMEOUT"}
                assert len(pool._threads) == 1 and not pool._queue
        finally:
            release.set()
        again = pool.evaluate([Task("slow", (), lambda _: 5)], 3000)
        assert again["slow"]["value"] == 5 and not calls
        assert out["slow"] == {"status":"TIMEOUT", "value":None}


def test_global_worker_ceiling_and_nonblocking_close_during_stall():
    entered, release = Event(), Event()
    active, lock = [], Lock()
    def blocked(_):
        with lock:
            active.append(1)
            if len(active) == 2:
                entered.set()
        release.wait(5)
        return "late result"
    pool = Pool(workers=2, capacity=2)
    with ThreadPoolExecutor(2) as callers:
        running = [callers.submit(pool.evaluate, [Task("same", (), blocked)], 8000) for _ in range(2)]
        try:
            assert entered.wait(3)
            assert statuses(pool.evaluate([Task("risk", (), blocked, 1000)])) == {"risk":"OVERLOADED"}
            start = monotonic()
            pool.close()
            pool.close()
            assert monotonic() - start < 1
            assert all(statuses(r.result(2)) == {"same":"CLOSED"} for r in running)
            assert statuses(pool.evaluate([Task("after", (), blocked)])) == {"after":"CLOSED"}
        finally:
            release.set()
            pool.close()
    for thread in pool._threads:
        thread.join(3)
        assert not thread.is_alive()
    assert len(active) == 2


def test_invalid_limits_and_zero_budget_never_start_threads():
    for limits in (dict(workers=0), dict(capacity=-1), dict(workers=True), dict(capacity=1.1)):
        with pytest.raises(ValueError):
            Pool(**limits)
    with closing(Pool()) as pool:
        assert pool.evaluate([]) == {}
        task = Task("unused", (), lambda _: None)
        for invalid in (True, -1, float("nan"), float("inf"), "100"):
            with pytest.raises(ValueError):
                pool.evaluate([task], invalid)
        assert pool.evaluate([task], 0)["unused"]["status"] == "TIMEOUT"
        assert not pool._threads


def test_output_budgets_and_metaclass_hooks_cannot_poison_another_evaluation():
    hooks = []
    class BadMeta(type):
        def __eq__(cls, other):
            hooks.append(other)
            return True
    class Imposter(metaclass=BadMeta):
        pass
    tree = [0]
    for _ in range(35):
        tree = [tree, tree]
    bad = [tree, 1 << 4096, "x" * (2 ** 20 + 1), Imposter(), {"x":"\ud800"}]
    with closing(Pool(workers=1)) as pool:
        out = pool.evaluate([Task(str(i), (), lambda _, x=x: x) for i, x in enumerate(bad)], 3000)
        assert set(statuses(out).values()) == {"INVALID_RESULT"}
        assert not hooks
        assert pool.evaluate([Task("clean", (), lambda _: 0)])["clean"]["status"] == "OK"


def test_oversized_declarations_fail_before_admission():
    with closing(Pool()) as pool:
        task = Task("work", (), lambda _: True)
        assert statuses(pool.evaluate(repeat(task))) == {"":"OVERLOADED"}
        assert statuses(pool.evaluate([Task("many", ("d",)*65537, task.run)])) == {"":"OVERLOADED"}
        assert not pool._threads


def test_thread_creation_error_has_no_task_or_environment_details(monkeypatch):
    def unavailable(_):
        raise RuntimeError("private OS failure")
    monkeypatch.setattr("research_backend.app.evaluation_pool.Thread.start", unavailable)
    with closing(Pool()) as pool:
        out = pool.evaluate([Task("work", (), lambda _: True)])
        assert out == {"work":{"status":"ERROR","value":None}}
        assert not pool._queue and not pool._threads
