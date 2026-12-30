"""Stopped paper session recovery. One isolated store per source and pool, no entry operation."""

import json
import os
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from inspect import getattr_static
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

type Guard = Callable[[str, str, str, str, int], str | None]
type Fault = Callable[[str], None] | None


class RecoveryError(ValueError):
    pass


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise RecoveryError(reason)


def _natural(*values: object) -> bool:
    return all(type(v) is int and v >= 0 for v in values)


def _text(*values: str) -> bool:
    return all(isinstance(v, str) and bool(v.strip()) for v in values)


def _encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(value: object) -> str:
    return sha256(_encode(value)).hexdigest()


def _stage(fault: Fault, stage: str) -> None:
    if fault is not None:
        fault(stage)


@dataclass(frozen=True)
class Position:
    reservation: str
    instrument: str
    side: Literal["BUY", "SELL"]
    quantity: int
    previous_ms: int

    def __post_init__(self) -> None:
        _require(
            _text(self.reservation, self.instrument)
            and self.side in ("BUY", "SELL")
            and _natural(self.quantity, self.previous_ms)
            and self.quantity > 0,
            "invalid position",
        )


@dataclass(frozen=True)
class Quote:
    source: str
    instrument: str
    generation: int
    observed_ms: int
    received_ms: int
    bid: int
    ask: int
    bid_size: int
    ask_size: int


@dataclass(frozen=True)
class Close:
    command_id: str
    reservation: str
    quantity: int
    quote: Quote


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    # Lock a stable sibling, never the inode that will be replaced.
    with path.with_name(path.name + ".lock").open("a+b") as handle:
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock, including on process death.


def _replace(path: Path, data: bytes, before: Callable[[], None]) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        before()
        if sys.platform == "win32":
            import ctypes

            # MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH
            if not ctypes.windll.kernel32.MoveFileExW(str(temp), str(path), 0x1 | 0x8):
                raise ctypes.WinError()
        else:
            os.replace(temp, path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def incident(path: Path, state: dict, reason: str, now_ms: int) -> None:
    """Independent append path, also usable with the last verified inventory during an outage."""
    row = {key: state[key] for key in ("source", "pool", "generation", "revision", "loss_ms", "last_authorized_ms")}
    row.update(
        at_ms=now_ms,
        reason=reason,
        oldest_request_ms=state["loss_ms"] if state["positions"] else None,
        remaining={k: p["quantity"] for k, p in state["positions"].items()},
    )
    with _file_lock(path), path.open("ab") as log:
        log.write(_encode(row) + b"\n")
        log.flush()
        os.fsync(log.fileno())


def _manifest(state: dict) -> dict:
    keys = ("version", "source", "pool", "generation", "revision", "cursor")
    return {**{k: state[k] for k in keys}, "sha256": _digest(state)}


def _decode(data: bytes) -> dict:
    doc = json.loads(data)
    state = doc["state"]
    _require(
        doc["manifest"] == _manifest(state) and state["version"] == 1 and state["stopped"] is True, "invalid checkpoint"
    )
    return state


def _fence(state: dict, generation: int, revision: int) -> None:
    _require(_natural(generation, revision) and generation == state["generation"], "stale generation")
    _require(revision == state["revision"], "stale revision")


def _authorize_quote(guard: Guard, receipt: dict, max_age_ms: int) -> str | None:
    """Bound guards must recheck observation and reduction authority against their current clock."""
    _require(callable(guard), "invalid authority guard")
    args = ("REDUCE", receipt["pool"], receipt["instrument"], receipt["reservation"], receipt["quantity"])
    missing = object()
    binding = getattr(guard, "binding", missing)
    check = getattr(guard, "authorize_quote", missing)
    if binding is missing and check is missing and getattr_static(guard, "binding", missing) is missing:
        # Only plain synthetic callbacks lack both a binding and a quote authorization method.
        return guard(*args)
    generation = getattr(binding, "generation", None)
    _require(
        _natural(generation)
        and generation == receipt["generation"]
        and getattr(binding, "source", None) == receipt["source"]
        and getattr(binding, "pool", None) == receipt["pool"],
        "authority binding mismatch",
    )
    loss = getattr(binding, "first_loss_ms", missing)
    _require(loss is None or (_natural(loss) and receipt["observed_ms"] > loss), "quote before authority recovery")
    if not callable(check):
        raise RecoveryError("missing quote authorization")
    return check(*args, receipt["observed_ms"], receipt["received_ms"], max_age_ms)


class Store:
    def __init__(self, path: Path, kind: Literal["sqlite", "file"], *, incidents: Path | None = None):
        _require(kind in ("sqlite", "file"), "unsupported ledger")
        self.path, self.kind = path, kind
        self.incidents = incidents or path.with_name(path.name + ".incidents")
        _require(self.incidents.resolve() != path.resolve(), "incident path must be independent")

    @contextmanager
    def _lock(self) -> Iterator[sqlite3.Connection | None]:
        if self.kind == "file":
            with _file_lock(self.path):
                yield None
        else:
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS checkpoint (id INTEGER PRIMARY KEY CHECK(id=1), data BLOB NOT NULL)"
                )
                yield db  # Uncommitted changes roll back on close.

    def _raw(self, db: sqlite3.Connection | None) -> bytes | None:
        if db is None:
            return self.path.read_bytes() if self.path.exists() else None
        row = db.execute("SELECT data FROM checkpoint WHERE id=1").fetchone()
        return row[0] if row else None

    def _load(self, db: sqlite3.Connection | None) -> dict:
        data = self._raw(db)
        if data is None:
            raise RecoveryError("missing checkpoint")
        return _decode(data)

    def _save(self, db: sqlite3.Connection | None, state: dict, before: Callable[[], None] = lambda: None) -> None:
        data = _encode({"state": state, "manifest": _manifest(state)})
        if db is None:
            _replace(self.path, data, before)
            _require(self._raw(db) == data, "checkpoint readback failed")
        else:
            db.execute("INSERT OR REPLACE INTO checkpoint VALUES (1,?)", (data,))
            before()
            db.commit()

    def _initialize(self, state: dict) -> dict:
        with self._lock() as db:
            _require(self._raw(db) is None, "existing checkpoint")
            self._save(db, state)
            return state

    def create(
        self, source: str, pool: str, positions: tuple[Position, ...], loss_ms: int, *, generation: int = 1
    ) -> dict:
        inventory = {p.reservation: asdict(p) for p in positions}
        _require(
            _text(source, pool)
            and _natural(loss_ms, generation)
            and generation > 0
            and len(inventory) == len(positions) > 0,
            "invalid inventory",
        )
        return self._initialize(
            dict(
                version=1,
                source=source,
                pool=pool,
                generation=generation,
                revision=1,
                positions=inventory,
                loss_ms=loss_ms,
                stopped=True,
                receipts={},
                outbox=[],
                cursor=0,
                last_authorized_ms=None,
                conflict=False,
            )
        )

    def read(self) -> dict:
        with self._lock() as db:
            return self._load(db)

    def backup(self) -> tuple[bytes, dict]:
        state = self.read()
        return _encode(state), _manifest(state)

    def restore(self, payload: bytes, manifest: dict) -> dict:
        """Only into a blank offline store using an independently retained manifest."""
        state = _decode(_encode({"state": json.loads(payload), "manifest": manifest}))
        _require(payload == _encode(state), "noncanonical backup")
        return self._initialize(state)

    def claim(self, generation: int, revision: int) -> dict:
        with self._lock() as db:
            state = self._load(db)
            _fence(state, generation, revision)
            state["generation"] += 1
            state["revision"] += 1
            state["conflict"] = False
            self._save(db, state)
            return state

    def settle(
        self,
        command: Close,
        *,
        generation: int,
        revision: int,
        now_ms: int,
        max_age_ms: int,
        guard: Guard,
        fault: Fault = None,
    ) -> dict:
        """Only complete reductions. A new generation must obtain its own quote for any new effect."""
        with self._lock() as db:
            state = self._load(db)
            _require(
                _natural(generation, revision, now_ms, max_age_ms) and generation == state["generation"],
                "stale generation or invalid clock",
            )
            _require(not state["conflict"], "writer stopped")
            _require(
                isinstance(command, Close)
                and isinstance(command.quote, Quote)
                and _text(command.command_id, command.reservation),
                "invalid close",
            )
            digest = _digest(asdict(command))
            prior = state["receipts"].get(command.command_id)
            if prior is not None:
                if prior["digest"] == digest:
                    return prior
                _fence(state, generation, revision)
                state["conflict"] = True
                state["revision"] += 1
                self._save(db, state)
                incident(self.incidents, state, "COMMAND_CONFLICT", now_ms)
                raise RecoveryError("conflicting command")
            _fence(state, generation, revision)
            try:
                receipt = _receipt(state, command, digest, now_ms, max_age_ms)
            except RecoveryError:
                incident(self.incidents, state, "UNPRICED", now_ms)
                raise
            # Preserve the pre-commit obligations for incident reporting if authority is lost.
            original = state
            state = {
                **state,
                "positions": state["positions"].copy(),
                "revision": receipt["revision"],
                "last_authorized_ms": now_ms,
            }
            del state["positions"][command.reservation]
            state["receipts"][command.command_id] = receipt
            state["outbox"].append(receipt)

            def authorize() -> None:
                _stage(fault, "before_commit")
                try:
                    reason = _authorize_quote(guard, receipt, max_age_ms)
                    _require(reason is None or _text(reason), "invalid authorization result")
                except Exception:
                    incident(self.incidents, original, "AUTHORITY_UNAVAILABLE", now_ms)
                    raise
                if reason is not None:
                    incident(self.incidents, original, "REDUCTION_DENIED", now_ms)
                    raise RecoveryError(reason)

            self._save(db, state, authorize)
            _stage(fault, "after_commit")
            return receipt

    def deliver(self, projection: "Projection", *, generation: int, revision: int, fault: Fault = None) -> bool:
        """At-least-once delivery. Ack only after the independent consumer committed this exact event."""
        with self._lock() as db:
            state = self._load(db)
            _fence(state, generation, revision)
            _require(not state["conflict"], "writer stopped")
            projection.verify(state)
            cursor = state["cursor"]
            if cursor == len(state["outbox"]):
                return False
            event = state["outbox"][cursor]
            _stage(fault, "before_publish")
            projection.publish(event)
            _stage(fault, "after_publish")
            state["cursor"] += 1
            state["revision"] += 1
            self._save(db, state, lambda: _stage(fault, "before_ack"))
            _stage(fault, "after_ack")
            return True


def _receipt(state: dict, command: Close, digest: str, now_ms: int, max_age_ms: int) -> dict:
    p = state["positions"].get(command.reservation)
    q = command.quote
    _require(p is not None and _natural(command.quantity) and command.quantity == p["quantity"], "unverified quantity")
    _require(
        q.source == state["source"]
        and q.instrument == p["instrument"]
        and _natural(q.generation)
        and q.generation == state["generation"],
        "unbound quote",
    )
    _require(
        _natural(q.observed_ms, q.received_ms, q.bid, q.ask, q.bid_size, q.ask_size)
        and max(state["loss_ms"], p["previous_ms"]) < q.observed_ms <= q.received_ms <= now_ms
        and now_ms - q.observed_ms <= max_age_ms
        and 0 < q.bid <= q.ask,
        "ineligible quote",
    )
    _require(now_ms >= (state["last_authorized_ms"] or 0), "clock regression")
    sell = p["side"] == "BUY"
    _require((q.bid_size if sell else q.ask_size) >= command.quantity, "insufficient depth")
    return dict(
        source=q.source,
        pool=state["pool"],
        command_id=command.command_id,
        event_id=command.command_id,
        sequence=len(state["outbox"]) + 1,
        digest=digest,
        revision=state["revision"] + 1,
        generation=q.generation,
        instrument=q.instrument,
        reservation=command.reservation,
        side="SELL" if sell else "BUY",
        price=q.bid if sell else q.ask,
        quantity=command.quantity,
        observed_ms=q.observed_ms,
        received_ms=q.received_ms,
        posted_ms=now_ms,
    )


@dataclass(frozen=True)
class Projection:
    """Independent durable inbox keyed by publication identity, with gap detection per source and pool."""

    path: Path

    def verify(self, state: dict) -> None:
        """A crash can leave exactly one committed publication ahead of the acknowledged prefix."""
        rows = []
        if self.path.exists():
            with closing(sqlite3.connect(self.path)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                    rows = db.execute(
                        "SELECT seq, data FROM events WHERE source=? AND pool=? ORDER BY seq",
                        (state["source"], state["pool"]),
                    ).fetchall()
        cursor, events = state["cursor"], state["outbox"]
        _require(cursor <= len(rows) <= min(cursor + 1, len(events)), "projection cursor mismatch")
        _require(
            all(seq == i + 1 and data == _encode(events[i]) for i, (seq, data) in enumerate(rows)),
            "projection content mismatch",
        )

    def rebuild(self, state: dict) -> None:
        """Replay the acknowledged prefix from a verified source checkpoint into a clean projection."""
        for event in state["outbox"][: state["cursor"]]:
            self.publish(event)
        self.verify(state)

    def publish(self, event: dict) -> bool:
        key = (event["source"], event["pool"], event["event_id"])
        data = _encode(event)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                source TEXT, pool TEXT, id TEXT, seq INTEGER, data BLOB,
                PRIMARY KEY(source,pool,id), UNIQUE(source,pool,seq))""")
            row = db.execute("SELECT data FROM events WHERE source=? AND pool=? AND id=?", key).fetchone()
            if row:
                _require(row[0] == data, "publication conflict")
                return False
            count, last = db.execute(
                "SELECT count(*),coalesce(max(seq),0) FROM events WHERE source=? AND pool=?", key[:2]
            ).fetchone()
            _require(count == last and event["sequence"] == last + 1, "publication gap")
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (*key, event["sequence"], data))
            db.commit()
            return True
