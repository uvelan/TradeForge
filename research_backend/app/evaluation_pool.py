"""Bounded, per-evaluation feature graph. Callbacks must be pure, local and finite.

Keys identify the complete immutable evidence, cutoff and computation version.
There is no result cache across runs. A deadline revokes publication and queued
work, not an already running Python callback. That worker keeps its slot until
the callback exits. Close the shared pool at application shutdown.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import islice
from math import isfinite
from threading import Condition, Thread
from time import monotonic
from typing import Callable, Iterable, TypeAlias


JSON: TypeAlias = str | bool | int | float | None | list["JSON"] | dict[str, "JSON"]
MAX_TASKS = 4096
MAX_EDGES = 65536
MAX_NODES = 16384
MAX_TEXT_BYTES = 1 << 20


@dataclass(frozen=True)
class Task:
    key: str
    dependencies: tuple[str, ...]
    run: Callable[[dict[str, JSON]], JSON]
    priority: int = 0  # Larger numbers run first, including prerequisite features.


def _result(status, value=None):
    return {"status": status, "value": value}


def _snapshot(value):
    """Bound expansion of repeated references, including nested aliases."""
    nodes, text = MAX_NODES, MAX_TEXT_BYTES

    def string(s):
        nonlocal text
        if type(s) is not str or len(s) > text:
            raise ValueError
        text -= len(s.encode("utf-8"))
        if text < 0:
            raise ValueError
        return s

    def visit(v, depth):
        nonlocal nodes
        nodes -= 1
        if nodes < 0 or depth > 48:
            raise ValueError
        # Identity checks avoid invoking arbitrary metaclass equality hooks.
        kind = type(v)
        if v is None or kind is bool:
            return v
        if kind is int and v.bit_length() <= 1024 or kind is float and isfinite(v):
            return v
        if kind is str:
            return string(v)
        if kind is dict and len(v) <= nodes:
            return {string(k): visit(item, depth+1) for k, item in v.items()}
        if kind is list and len(v) <= nodes:
            return [visit(item, depth+1) for item in v]
        raise ValueError

    return visit(value, 0)


def _ordered(graph, children):
    """Iterative two-pass SCC traversal. Preserve unrelated work on cyclic input."""
    postorder, seen = [], set()
    for root in graph:
        stack = [(root, False)]
        while stack:
            key, finished = stack.pop()
            if finished:
                postorder.append(key)
            elif key not in seen:
                seen.add(key)
                stack.append((key, True))
                stack.extend((dep, False) for dep in graph[key] if dep not in seen)
    cycles = set()
    for root in reversed(postorder):
        if root not in seen:
            continue
        component, stack = [], [root]
        while stack:
            key = stack.pop()
            if key in seen:
                seen.remove(key)
                component.append(key)
                stack.extend(children[key])
        if len(component) > 1 or root in graph[root]:
            cycles.update(component)
    return postorder, cycles


class _Plan:
    """The caller alone owns this graph. Workers receive only the ready inputs."""

    def __init__(self, declarations):
        self.tasks, self.results = {}, {}
        self.ready, self.waiting = [], {}
        self.children = defaultdict(list)
        self.priority = {}
        for task in declarations:
            if type(task) is not Task or type(task.key) is not str or not task.key:
                self.results[""] = _result("INVALID_TASK")
                continue
            key = task.key
            first = self.tasks.get(key)
            deps = task.dependencies
            if (type(deps) is not tuple or any(type(d) is not str or not d for d in deps)
                    or len(set(deps)) != len(deps) or type(task.priority) is not int
                    or not callable(task.run) or first and (first.dependencies != deps or first.run is not task.run)):
                self.results[key] = _result("INVALID_TASK")
                continue
            self.tasks[key] = task
            self.priority[key] = max(task.priority, self.priority.get(key, task.priority))

        graph = {}
        for key, task in self.tasks.items():
            if key in self.results:
                continue
            if any(d not in self.tasks and d not in self.results for d in task.dependencies):
                self.results[key] = _result("MISSING_DEPENDENCY")
                continue
            graph[key] = task.dependencies
        # Invalid nodes are already terminal. Keep their descendants in the
        # graph so a blocked dependent is distinct from the original fault.
        for key in graph:
            graph[key] = tuple(d for d in graph[key] if d in graph)
            for dep in graph[key]:
                self.children[dep].append(key)
        order, cycles = _ordered(graph, self.children)
        for key in cycles:
            self.results[key] = _result("CYCLE")
        for key in order:
            if key not in self.results:
                if any(d in self.results for d in self.tasks[key].dependencies):
                    self.results[key] = _result("DEPENDENCY_FAILED")
                else:
                    self.waiting[key] = len(graph[key])
        for key in reversed(order):
            if key in self.waiting:
                for dep in graph[key]:
                    self.priority[dep] = max(self.priority[dep], self.priority[key])
                if not self.waiting[key]:
                    heappush(self.ready, (-self.priority[key], key))

    def complete(self, key, result):
        queue = [(key, result)]
        while queue:
            parent, outcome = queue.pop()
            if parent in self.results:
                continue
            self.results[parent] = outcome
            for child in self.children[parent]:
                if child in self.results:
                    continue
                if outcome["status"] != "OK":
                    queue.append((child, _result("DEPENDENCY_FAILED")))
                else:
                    self.waiting[child] -= 1
                    if self.waiting[child] == 0:
                        heappush(self.ready, (-self.priority[child], child))

    def output(self, unfinished):
        for key in self.tasks:
            if key not in self.results:
                self.results[key] = _result(unfinished)
        return dict(sorted(self.results.items()))


@dataclass(eq=False)
class _Batch:
    deadline: float
    completed: list = field(default_factory=list)
    cancelled: bool = False


@dataclass(eq=False)
class _Job:
    rank: tuple[int, int]
    batch: _Batch
    task: Task
    inputs: dict

    def execute(self):
        if monotonic() >= self.batch.deadline:
            return _result("TIMEOUT")
        try:
            inputs = _snapshot(self.inputs)
        except BaseException:
            return _result("DEPENDENCY_FAILED")
        try:
            if monotonic() >= self.batch.deadline or self.batch.cancelled:
                return _result("TIMEOUT")
            answer = self.task.run(inputs)
        except BaseException:
            # Isolate even a plugin raising SystemExit. Never return exception
            # text, callback representations, tracebacks or operator inputs.
            return _result("ERROR")
        try:
            if monotonic() >= self.batch.deadline or self.batch.cancelled:
                return _result("TIMEOUT")
            return _result("OK", _snapshot(answer))
        except BaseException:
            return _result("INVALID_RESULT")


class Pool:
    """A bounded priority queue and fixed lazy workers shared by all callers.

    Capacity includes running jobs. Large graphs enter in waves. A competing
    graph is refused at saturation unless it can displace lower-priority
    queued work. A running callback is never preempted or replaced.
    """

    def __init__(self, workers=2, capacity=16):
        if any(type(n) is not int or n < 1 for n in (workers, capacity)):
            raise ValueError("Positive integer worker and capacity limits required")
        self._workers = min(workers, capacity)
        self._capacity = capacity
        self._wake = Condition()
        self._threads = []
        self._queue = []
        self._running = self._counter = 0
        self._closed = False

    def _worker(self):
        while True:
            with self._wake:
                self._wake.wait_for(lambda: self._closed or self._queue)
                if self._closed:
                    return
                job = min(self._queue, key=lambda j: j.rank)
                self._queue.remove(job)
                self._running += 1
            result = job.execute()
            with self._wake:
                self._running -= 1
                if not self._closed and not job.batch.cancelled and monotonic() < job.batch.deadline:
                    job.batch.completed.append((job.task.key, result))
                self._wake.notify_all()
            del job, result

    def _submit(self, batch, task, priority, inputs):
        """Called under the condition. Equal priority is first in, first out."""
        if self._running + len(self._queue) >= self._capacity:
            if not self._queue:
                return False
            victim = max(self._queue, key=lambda j: j.rank)
            if victim.batch is batch or -priority >= victim.rank[0]:
                return False
            self._queue.remove(victim)
            victim.batch.completed.append((victim.task.key, _result("OVERLOADED")))
        if len(self._threads) < min(self._workers, self._running + len(self._queue) + 1):
            thread = Thread(target=self._worker, name="tradeforge-evaluation", daemon=True)
            thread.start()
            self._threads.append(thread)
        self._counter += 1
        self._queue.append(_Job((-priority, self._counter), batch, task, inputs))
        self._wake.notify_all()
        return True

    def evaluate(self, tasks: Iterable[Task], timeout_ms=150) -> dict[str, dict]:
        """Return sorted key -> {status, value} for a caller-built graph.

        A duplicate key must reference the identical callable and dependencies.
        Within a run, dependency copies and callback results each have a budget
        of MAX_NODES JSON values, MAX_TEXT_BYTES UTF-8 bytes, depth 48 and
        1,024-bit integers. Oversized graphs are rejected in full under the
        reserved empty key. The caller supplies already bounded, local inputs.
        """
        if (type(timeout_ms) is not int and type(timeout_ms) is not float
                or not 0 <= timeout_ms <= 86_400_000):
            raise ValueError("Invalid evaluation deadline")
        batch = _Batch(monotonic() + timeout_ms / 1000)
        declarations = list(islice(tasks, MAX_TASKS + 1))
        edges = sum(len(t.dependencies) for t in declarations if type(t) is Task and type(t.dependencies) is tuple)
        if len(declarations) > MAX_TASKS or edges > MAX_EDGES:
            # An overlong iterable may be infinite. Never execute a partial
            # comparison. The empty key reports rejection of the whole run.
            return {"": _result("OVERLOADED")}
        plan = _Plan(declarations)
        pending = 0
        try:
            while pending or plan.ready:
                with self._wake:
                    completed, batch.completed = batch.completed, []
                    closed = self._closed
                for key, result in completed:
                    pending -= 1
                    plan.complete(key, result)
                if closed or monotonic() >= batch.deadline:
                    return plan.output("CLOSED" if closed else "TIMEOUT")
                while plan.ready:
                    negative, key = plan.ready[0]
                    task = plan.tasks[key]
                    inputs = {d: plan.results[d]["value"] for d in task.dependencies}
                    try:
                        with self._wake:
                            closed = self._closed
                            expired = monotonic() >= batch.deadline
                            if not closed and not expired:
                                # A worker can free a slot between submissions. Process
                                # its result first, since it may unblock higher priority work.
                                if batch.completed:
                                    break
                                accepted = self._submit(batch, task, -negative, inputs)
                    except RuntimeError:
                        return plan.output("ERROR")
                    if closed or expired:
                        return plan.output("CLOSED" if closed else "TIMEOUT")
                    if not accepted and pending:
                        break
                    heappop(plan.ready)
                    if accepted:
                        pending += 1
                    else:
                        plan.complete(key, _result("OVERLOADED"))
                if pending:
                    with self._wake:
                        if not batch.completed and not self._closed:
                            self._wake.wait(batch.deadline - monotonic())
            return plan.output("DEPENDENCY_FAILED")
        finally:
            with self._wake:
                batch.cancelled = True
                batch.completed.clear()
                self._queue = [j for j in self._queue if j.batch is not batch]
                self._wake.notify_all()

    def close(self):
        """Revoke queued work and wake pending evaluations without blocking."""
        with self._wake:
            self._closed = True
            self._queue.clear()
            self._wake.notify_all()
