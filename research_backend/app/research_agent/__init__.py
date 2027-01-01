"""Offline case coordinator. Model outputs are bounded evidence requests or advisory notes."""

import hashlib
import json
from typing import Literal
from uuid import uuid4

from pydantic import Field

from ..contracts_v2 import ID, Record, Snapshot, Stamp
from ..evidence_metrics_v2 import EvidenceMetrics
from ..research_tools import Request, Unavailable


class Task(Record):
    snapshot: Snapshot
    portfolio: ID
    case: ID
    version: Stamp
    deadline: Stamp
    model: ID
    references: tuple[Request, ...] = Field(min_length=1, max_length=6)

    @property
    def key(self):
        s = self.snapshot
        return digest(["research", s.scope.venue, s.profile, self.portfolio, self.case, self.version])


class Fact(Record):
    tool: ID
    field: ID
    value: int
    reference: ID


class Reply(Record):
    request: tuple[ID, ...] = Field(default=(), max_length=3)
    conclusion: Literal["observe", "wait", "reject", "investigate", "insufficient"] = "insufficient"
    facts: tuple[Fact, ...] = Field(default=(), max_length=8)
    contrary: Literal["missing", "conflict", "recomputed", "none"] = "none"


class Result(Record):
    decision: Literal["observe", "wait", "reject", "investigate", "insufficient", "expired"]
    cause: ID
    citations: tuple[ID, ...]
    expires: Stamp
    calls: Stamp
    reads: Stamp


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Coordinator:
    """Each step commits its debit before invoking any injected offline dependency."""

    venues: frozenset[str]

    allowed: frozenset[str]

    def __init__(self, task, store, current, clock, *, metrics=None):
        t = Task.model_validate(task)
        if (
            t.snapshot.scope.venue not in self.venues
            or t.deadline > t.snapshot.expires_ms
            or len({r.tool for r in t.references}) != len(t.references)
            or any(
                r.tool not in self.allowed
                or r.snapshot != t.snapshot
                or r.subject != t.snapshot.scope.subject
                or r.purpose != "research"
                for r in t.references
            )
        ):
            raise PermissionError("Scope mismatch")
        self.market = "FX" if t.snapshot.scope.venue == "FX" else "INDIA"
        self.metrics = metrics or EvidenceMetrics(self.market)
        self.task = t
        self._pin = digest(t.model_dump(mode="json"))
        self._store, self._current, self._clock = store, current, clock

    def _live(self, row):
        s = self.task.snapshot
        if "owner" in row and row["owner"] != [
            s.epochs.owner,
            s.epochs.rights,
            s.position,
            s.profile,
            s.scope.venue == "FX",
        ]:
            raise PermissionError("Stale owner")
        if row.setdefault("pin", self._pin) != self._pin:
            raise PermissionError("Case version collision")
        if row.get("invalid"):
            return False
        try:
            live = self._current(self.task)
            now = self._clock()
            if (
                live is True
                and type(now) == int
                and row.get("time", self.task.snapshot.scope.cutoff_ms) <= now < row.get("expires", self.task.deadline)
            ):
                row["time"] = now
                return True
        except Exception:
            pass
        row["invalid"] = True
        if row.pop("outbox", None):
            row["correction"] = self.task.key
        return False

    def _reserve(self, phase, amount=1):
        with self._store.transaction(self.task.key) as row:
            if not self._live(row) or "result" in row:
                return False
            if phase == "planner" and row.get("calls"):
                return False
            if phase == "planner":
                row["attempt"] = str(uuid4())
            if phase == "read":
                if row.get("rounds", 0) >= 2 or row.get("reads", 0) + amount > 6:
                    return False
                row["rounds"] = row.get("rounds", 0) + 1
                row["reads"] = row.get("reads", 0) + amount
            else:
                if row.get("calls", 0) >= 3:
                    return False
                row["calls"] = row.get("calls", 0) + 1
            row.setdefault("steps", []).append(phase)
            return True

    def _finish(self, decision, cause, refs):
        with self._store.transaction(self.task.key) as row:
            live = self._live(row)
            if not live:
                decision, cause, refs = "expired", "stale", ()
            if (
                live
                and cause == "verified"
                and (row.get("calls") != 3 or not row.get("reads") or not refs or row["steps"][-1] != "synthesis")
            ):
                raise PermissionError("No verified investigation")
            result = Result(
                decision=decision,
                cause=cause,
                citations=tuple(sorted(set(refs))),
                expires=row.get("expires", self.task.deadline),
                calls=row.get("calls", 0),
                reads=row.get("reads", 0),
            )
            if "result" not in row:
                row["result"] = result.model_dump(mode="json")
                if live and decision != "insufficient":
                    row["outbox"] = self.task.key
            elif live and row["result"] != result.model_dump(mode="json"):
                raise PermissionError("Competing disposition")
            return result

    def reconcile(self, retired):
        """Consume a trusted local worker-retirement proof under the case lock.
        Active workers and absent proofs keep their reservations. No new dispatch.
        """
        with self._store.transaction(self.task.key) as row:
            if not row.get("calls"):
                return None
            if "result" in row:
                if self._live(row):
                    return Result.model_validate_json(json.dumps(row["result"]))
                return None
            if row.get("pin") != self._pin:
                raise PermissionError("Case version collision")
            if retired(self.task, row["attempt"]) is not True:
                raise PermissionError("Worker retirement is unresolved")
            live = self._live(row)
            result = Result(
                decision="insufficient" if live else "expired",
                cause="interrupted" if live else "stale",
                citations=(),
                expires=row.get("expires", self.task.deadline),
                calls=row["calls"],
                reads=row.get("reads", 0),
            )
            row["result"] = result.model_dump(mode="json")
            return result if live else None

    def current(self):
        with self._store.transaction(self.task.key) as row:
            if self._live(row) and "result" in row:
                return Result.model_validate_json(json.dumps(row["result"]))
            return None

    def investigate(self, catalogue, fixture):
        with self.metrics.measure(self.market, "case"):
            result = self._run(catalogue, fixture)
            if result and result.decision == "expired":
                self.metrics.record(self.market, "expired")
            return result

    def _run(self, catalogue, fixture):
        options = {r.tool: r for r in self.task.references}
        reviewed = ()
        facts = []
        refs = []
        for phase in ("planner", "critic", "synthesis"):
            if not self._reserve(phase):
                return self.current()
            try:
                payload = json.dumps(
                    dict(phase=phase, options=sorted(options), facts=[f.model_dump() for f in facts]),
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
                if fixture is None:
                    self.metrics.record(self.market, "missing_providers")
                    raise Unavailable()
                if len(payload) > 8192:
                    raise Unavailable()
                with self.metrics.measure(self.market, "model"):
                    raw = fixture(self.task.model, payload)
                if type(raw) != bytes or len(raw) > 4096:
                    raise Unavailable()
                reply = Reply.model_validate_json(raw)
                self.metrics.record(self.market, "completions")
                if any(f not in facts for f in reply.facts):
                    return self._finish("insufficient", "unsupported", ())
                if reply.contrary in ("missing", "conflict"):
                    return self._finish("investigate", reply.contrary, refs)
                if phase == "synthesis":
                    if reply.request or not reply.facts or not reviewed or any(f not in reviewed for f in reply.facts):
                        return self._finish("insufficient", "unverified", ())
                    return self._finish(reply.conclusion, "verified", refs)
                if phase == "critic":
                    reviewed = reply.facts if reply.contrary == "recomputed" else ()
                if reply.request:
                    if (
                        len(set(reply.request)) != len(reply.request)
                        or any(k not in options for k in reply.request)
                        or not self._reserve("read", len(reply.request))
                    ):
                        raise Unavailable()
                    for key in reply.request:
                        req = options.pop(key)
                        with self._store.transaction(self.task.key) as row:
                            if not self._live(row):
                                return None
                        from ..research_tools import Projection

                        with self.metrics.measure(self.market, "reader"):
                            projection = Projection.model_validate(catalogue.read(req))
                        if (
                            projection.request != req
                            or projection.access != "model"
                            or any(
                                c.scope != req.snapshot.scope or c.available_ms > req.snapshot.scope.cutoff_ms
                                for c in projection.fields
                            )
                        ):
                            raise Unavailable()
                        with self._store.transaction(self.task.key) as row:
                            row["expires"] = min(row.get("expires", self.task.deadline), projection.expires_ms)
                            if not self._live(row):
                                return None
                        for cell in projection.fields:
                            facts.append(Fact(tool=key, field=cell.name, value=cell.value, reference=cell.source))
                            refs.append(cell.source)
                            if cell.name in ("conflicts", "omissions", "locked", "missing", "gaps") and cell.value:
                                return self._finish("investigate", "incomplete", refs)
                elif phase == "planner":
                    return self._finish("insufficient", "no_evidence", ())
            except TimeoutError:
                self.metrics.record(self.market, "timeouts")
                return self._finish("insufficient", "unavailable", ())
            except Exception:
                self.metrics.record(self.market, "unavailable")
                return self._finish("insufficient", "unavailable", ())
        raise AssertionError
