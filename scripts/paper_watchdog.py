"""Fail-closed supervision shared by the isolated paper controller and worker."""

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from time import monotonic, sleep

ADMISSION_MS = 45_000
DIAGNOSTIC_MS = 46_000


def current(record, epoch, now, *, diagnostic=False):
    """A recent diagnostic heartbeat never extends the shorter admission lease."""
    if not isinstance(record, dict) or not epoch or record.get("epoch") != epoch:
        return False
    stamp = record.get("at")
    if type(now) is not int or type(stamp) is not int or stamp <= 0:
        return False
    return 0 <= now - stamp < (DIAGNOSTIC_MS if diagnostic else ADMISSION_MS + 1)


def approved(health, state, now):
    """Require matching committed evidence, including after takeover."""
    if not isinstance(state, dict) or not isinstance(health, dict):
        return False
    epoch = state.get("epoch")
    return bool(
        health.get("health") == "OK"
        and current(health, epoch, now)
        and current(state, epoch, now)
        and state.get("worker_pid")
        and state["worker_pid"] == health.get("worker_pid")
        and state["seq"] == health.get("seq")
    )


@contextmanager
def admission_lock(folder):
    """Compete in the same SQLite transaction domain as scripts.india_paper.

    A missing lock database is not authority to create one. Protective work
    continues when this optional admission lease is unavailable.
    """
    try:
        db = sqlite3.connect((folder / "writer.sqlite3").as_uri() + "?mode=rw", uri=True, timeout=0)
    except sqlite3.Error:
        yield False
        return
    with closing(db):
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            yield False
        else:
            yield True


@dataclass
class Watchdog:
    epoch: str
    supervisor_pid: int
    wall_ms: object
    monotonic_s: object = monotonic
    wait: object = sleep
    last: dict | None = None

    def poll(self, snapshot, publish, *, owner, resources):
        """Revoke on the first failed read. Retry only transient locks.

        snapshot must be nonblocking (SQLite timeout=0). A short retry cap
        preserves the outer loop's observation cadence even on a frozen clock.
        """
        start = self.monotonic_s()
        seen = self.last or {}
        deadline = min(self.wall_ms() + 250, seen.get("at", self.wall_ms()) + ADMISSION_MS)

        def report(reason, state):
            receipt = dict(
                epoch=self.epoch, supervisor_pid=self.supervisor_pid,
                worker_pid=state.get("worker_pid"), seq=state.get("seq"),
                health=reason, at=state.get("at"), checked_ms=self.wall_ms(),
            )
            publish(receipt)
            return receipt

        for delay in (.025, .05, .1, 0):
            try:
                row = snapshot()
                now = self.wall_ms()
                if row.get("epoch") != self.epoch or not owner(row):
                    return report("OWNER_MISMATCH", seen)
                if seen and (
                    row["seq"] < seen["seq"] or row["at"] < seen["at"]
                    or row["worker_pid"] != seen["worker_pid"]
                    or (row["seq"] == seen["seq"] and row["at"] != seen["at"])
                ):
                    return report("DIVERGENCE", seen)
                if not current(row, self.epoch, now):
                    return report("STALE", seen)
                if not resources():
                    return report("RESOURCE_FAULT", seen)
                self.last = {k: row[k] for k in ("seq", "at", "worker_pid")}
                return report("OK", self.last)
            except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                fault = report("READ_FAULT", seen)
                transient = getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                if (not transient or not delay or self.wall_ms() + delay * 1000 >= deadline
                        or self.monotonic_s() - start + delay >= .25):
                    return fault
                self.wait(delay)
        return fault
