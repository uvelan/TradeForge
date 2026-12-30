"""Offline cost rehearsal. Dispatch is a local SQLite record. There is no external transport."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Never

USD = 1_000_000
PLANNED, FLEXIBLE, RESERVE = 81 * USD, 9 * USD, 10 * USD
WORK_LIMIT = PLANNED + FLEXIBLE


class MeterError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Plan:
    model: str
    inputs: int  # Includes the entire structured request and its output schema.
    outputs: int  # Combined visible and reasoning allowance.
    illustrative_calls: int
    illustrative_cost: int


PLANS = MappingProxyType(
    {
        "critique": Plan("mini", 2500, 500, 8000, 4125),
        "audit": Plan("full", 6000, 1500, 600, 37500),
        "summary": Plan("mini", 10000, 1000, 1000, 12000),
        "review": Plan("full", 24000, 2000, 150, 90000),
    }
)
VERDICTS = ("retain", "investigate", "insufficient")


def _number(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**53


def _encode(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _hash(data: bytes) -> str:
    return sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class Prompt:
    task: str
    category: str
    count: int

    def encode(self) -> bytes:
        # Positive allowlist. No free-text notes, prices, identities, balances or source IDs.
        if (
            type(self.task) is not str
            or self.task not in PLANS
            or type(self.category) is not str
            or self.category not in ("delay", "coverage", "cost", "settlement")
            or type(self.count) is not int
            or not 1 <= self.count <= 10_000
        ):
            raise MeterError("invalid redacted prompt")
        return _encode(
            {
                "schema": 1,
                "task": self.task,
                "category": self.category,
                "count": self.count,
                "response": {"verdict": VERDICTS},
            }
        )


@dataclass(frozen=True, slots=True)
class Request:
    request_id: str
    sources: tuple[str, ...]
    prompt: Prompt


@dataclass(frozen=True, slots=True)
class Policy:
    enabled: bool = False
    data_consent: bool = False
    spend_consent: bool = False
    exclusive: bool = False
    project: str = "offline"


@dataclass(frozen=True, slots=True)
class Rate:
    """Synthetic integer microdollars per million tokens. Never a provider price quote."""

    input_per_million: int
    output_per_million: int
    valid_from_ms: int
    expires_ms: int

    def valid(self, now: int) -> bool:
        return (
            all(_number(x) for x in asdict(self).values())
            and min(self.input_per_million, self.output_per_million) > 0
            and self.valid_from_ms <= now < self.expires_ms
        )

    def cost(self, inputs: int, outputs: int) -> int:
        amount = inputs * self.input_per_million + outputs * self.output_per_million
        return (amount + 999_999) // 1_000_000


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    charged: int
    verdict: str


@dataclass(frozen=True, slots=True)
class Receipt:
    status: str
    ceiling: int
    admitted_ms: int
    usage: Usage | None


@dataclass(frozen=True, slots=True)
class Snapshot:
    spent: int
    reserved: int
    remaining: int
    frozen: bool
    dispatches: int
    lifetime_spent: int
    reason: str


def _id(label: str) -> str:
    if type(label) is not str or not label.strip():
        raise MeterError("invalid local identifier")
    return _hash(label.encode())


def _receipt(row: sqlite3.Row) -> Receipt:
    usage = Usage(**json.loads(row["usage"])) if row["usage"] is not None else None
    return Receipt("settled" if usage else "reserved", row["ceiling"], row["at_ms"], usage)


def _snapshot(db: sqlite3.Connection, day: str) -> Snapshot:
    # A prior month's uncertain charge continues consuming current headroom until reconciled.
    spent, pending, count, total = db.execute(
        """
        SELECT coalesce(sum(CASE WHEN month=? THEN charged END),0),
               coalesce(sum(CASE WHEN usage IS NULL THEN ceiling END),0),
               count(*), coalesce(sum(charged),0) FROM calls""",
        (day[:7],),
    ).fetchone()
    verified, reason = db.execute("SELECT verified_day,reason FROM meter").fetchone()
    reason = reason or ("DAILY_RECONCILIATION" if verified != day else "")
    return Snapshot(spent, pending, WORK_LIMIT - spent - pending, bool(reason), count, total, reason)


def _freeze(db: sqlite3.Connection, reason: str) -> Never:
    db.execute("UPDATE meter SET reason=?", (reason,))
    db.commit()
    raise MeterError(reason)


class Gateway:
    """One project and one durable database for all fake callers. Consent and lineage are live checks."""

    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], int],
        authorize_prompt: Callable[[tuple[str, ...], bytes], bool],
        rate: Callable[[str], Rate | None],
        policy: Callable[[], Policy] = Policy,
    ):
        self.path = path.resolve()
        self._clock, self._authorize, self._rate, self._policy = clock, authorize_prompt, rate, policy

    def _now(self) -> tuple[int, str]:
        now = self._clock()
        if not _number(now) or now > 253402300799999:
            raise MeterError("invalid clock")
        return now, datetime.fromtimestamp(now // 1000, UTC).date().isoformat()

    def initialize(self) -> None:
        """Explicit provisioning only. Lost meters are never auto-created by callers."""
        with self.path.open("xb"):
            pass
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now, day = self._now()
            policy = self._policy()
            db.execute("""CREATE TABLE meter (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), project TEXT NOT NULL,
                last_ms INTEGER NOT NULL, verified_day TEXT NOT NULL, reason TEXT NOT NULL)""")
            db.execute("INSERT INTO meter VALUES(1,?,?,?,'')", (_id(policy.project), now, day))
            db.execute("""CREATE TABLE calls (
                id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL, month TEXT NOT NULL, at_ms INTEGER NOT NULL,
                payload BLOB NOT NULL, rate BLOB NOT NULL, ceiling INTEGER NOT NULL,
                usage BLOB, charged INTEGER, settled_ms INTEGER)""")

    @contextmanager
    def _transaction(self) -> Iterator[tuple[sqlite3.Connection, int, str]]:
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                meter = db.execute("SELECT * FROM meter WHERE singleton=1").fetchone()
                if not meter:
                    raise MeterError("missing meter")
                now, day = self._now()
                if now < meter["last_ms"]:
                    _freeze(db, "CLOCK_REGRESSION")
                if _id(self._policy().project) != meter["project"]:
                    raise MeterError("wrong project")
                db.execute("UPDATE meter SET last_ms=?", (now,))
                yield db, now, day
        except sqlite3.Error as exc:
            raise MeterError("meter unavailable") from exc

    def snapshot(self) -> Snapshot:
        with self._transaction() as (db, _, day):
            return _snapshot(db, day)

    def submit(self, request: Request) -> Receipt:
        if (
            type(request) is not Request
            or type(request.prompt) is not Prompt
            or type(request.sources) is not tuple
            or not request.sources
            or any(type(s) is not str or not s.strip() for s in request.sources)
            or len(set(request.sources)) != len(request.sources)
        ):
            raise MeterError("invalid request")
        payload = request.prompt.encode()
        plan = PLANS[request.prompt.task]
        key = _id(request.request_id)
        fingerprint = _hash(_encode((sorted(request.sources), _hash(payload))))
        with self._transaction() as (db, now, day):
            prior = db.execute("SELECT * FROM calls WHERE id=?", (key,)).fetchone()
            if prior:
                if prior["fingerprint"] != fingerprint:
                    raise MeterError("request conflict")
                return _receipt(prior)
            if db.execute("SELECT 1 FROM calls WHERE fingerprint=?", (fingerprint,)).fetchone():
                raise MeterError("duplicate evidence")
            state = _snapshot(db, day)
            if state.frozen:
                raise MeterError(state.reason)
            if self._authorize(request.sources, payload) is not True:
                raise MeterError("disclosure not authorized")
            try:
                rate = self._rate(plan.model)
            except Exception:
                _freeze(db, "UNKNOWN_RATE")
            if type(rate) is not Rate or not rate.valid(now):
                _freeze(db, "UNKNOWN_RATE")
            ceiling = rate.cost(plan.inputs, plan.outputs)
            if ceiling > state.remaining:
                raise MeterError("work limit")
            admitted, current_day = self._now()
            if admitted < now or current_day != day:
                _freeze(db, "CLOCK_BOUNDARY")
            if not rate.valid(admitted):
                _freeze(db, "UNKNOWN_RATE")
            db.execute("UPDATE meter SET last_ms=?", (admitted,))
            policy = self._policy()
            if (
                type(policy) is not Policy
                or not all(
                    v is True for v in (policy.enabled, policy.data_consent, policy.spend_consent, policy.exclusive)
                )
                or _id(policy.project) != db.execute("SELECT project FROM meter").fetchone()[0]
            ):
                raise MeterError("dispatch disabled")
            # Pricing, clock and policy callbacks can invalidate an earlier disclosure decision.
            if self._authorize(request.sources, payload) is not True:
                raise MeterError("disclosure not authorized")
            db.execute(
                "INSERT INTO calls VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)",
                (key, fingerprint, day[:7], admitted, payload, _encode(asdict(rate)), ceiling),
            )
            return Receipt("reserved", ceiling, admitted, None)

    def settle(self, request_id: str, usage: Usage) -> Receipt:
        """Reconcile trusted synthetic usage against the exact rates pinned on admission."""
        with self._transaction() as (db, now, _):
            row = db.execute("SELECT * FROM calls WHERE id=?", (_id(request_id),)).fetchone()
            if row is None:
                _freeze(db, "UNMETERED_USAGE")
            prior = _receipt(row)
            if prior.usage is not None:
                if type(usage) is Usage and row["usage"] == _encode(asdict(usage)):
                    return prior
                _freeze(db, "USAGE_CONFLICT")
            plan = PLANS[json.loads(row["payload"])["task"]]
            rate = Rate(**json.loads(row["rate"]))
            if (
                type(usage) is not Usage
                or type(usage.verdict) is not str
                or usage.verdict not in VERDICTS
                or not all(
                    _number(v) for v in (usage.input_tokens, usage.output_tokens, usage.reasoning_tokens, usage.charged)
                )
                or not 0 < usage.input_tokens <= plan.inputs
                or usage.output_tokens == 0
                or usage.output_tokens + usage.reasoning_tokens > plan.outputs
                or usage.charged != rate.cost(usage.input_tokens, usage.output_tokens + usage.reasoning_tokens)
                or usage.charged > prior.ceiling
            ):
                _freeze(db, "USAGE_MISMATCH")
            db.execute(
                "UPDATE calls SET usage=?,charged=?,settled_ms=? WHERE id=?",
                (_encode(asdict(usage)), usage.charged, now, _id(request_id)),
            )
            return Receipt("settled", prior.ceiling, prior.admitted_ms, usage)

    def reconcile(self, confirmed_total: int) -> Snapshot:
        """Compare verified lifetime charges in microdollars. No outstanding hold is released here."""
        with self._transaction() as (db, _, day):
            state = _snapshot(db, day)
            if not _number(confirmed_total) or confirmed_total != state.lifetime_spent:
                _freeze(db, "TOTAL_MISMATCH")
            db.execute("UPDATE meter SET verified_day=?,reason=''", (day,))
            return _snapshot(db, day)
