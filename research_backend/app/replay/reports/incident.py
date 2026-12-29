"""Isolated synthetic observer exercise. Never starts a live worker or contacts a provider."""
import json
import os
import time
from dataclasses import dataclass
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path

from ...paper_authority import ACTIONS, Grant, Guard, State
from ..receipts._checks import check


@dataclass(frozen=True)
class Drill:
    cadence_ms: int
    incident_ms: int
    observer_stopped: bool
    writer_fenced: bool
    fresh_allowed: bool
    heartbeat_age_ms: int


def _ms() -> int:
    return time.monotonic_ns() // 1_000_000


def _observe(path: Path, channel: Connection) -> None:
    channel.send(_ms())
    time.sleep(1)
    lost = _ms()
    with path.open("xb") as log:
        log.write(json.dumps(dict(event="FEED_LOST", detected_ms=lost)).encode())
        log.flush()
        os.fsync(log.fileno())
    channel.send((lost, _ms()))
    # Stay alive until explicitly killed. Bound the lifetime if the parent crashes.
    time.sleep(30)


def drill(path: Path) -> Drill:
    """Stop a disposable child and check the same writer before and after heartbeat expiry."""
    context = get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    observer = context.Process(target=_observe, args=(path, sender), daemon=True)
    observer.start()
    try:
        sender.close()
        check(receiver.poll(20), "missing first heartbeat")
        first = receiver.recv()
        state = State("test", "session", "policy", "fake", 1, ("instrument",),
                      tuple(Grant(a, 1, first, first+60_000) for a in ACTIONS), (), first, True)
        guard = Guard(state, lambda: state, _ms, protection_only=False)
        fresh = guard("INCREASE", "test", "instrument", None, 1) is None
        check(fresh and receiver.poll(7), "missing healthy writer or loss observation")
        lost, synced = receiver.recv()
        check(observer.is_alive(), "observer already stopped")
        observer.kill()
        observer.join(timeout=5)
        stopped = not observer.is_alive() and observer.exitcode not in (0, None)
        check(stopped, "observer still running")
    finally:
        receiver.close()
        if observer.is_alive():
            observer.kill()
            observer.join(timeout=5)
        observer.close()
    check(json.loads(path.read_bytes()) == dict(event="FEED_LOST", detected_ms=lost), "missing incident")
    # Withhold the feed-loss signal from the writer. Only its own clock and the
    # original heartbeat can cause the refusal, while grants remain effective.
    while (remaining := first + 5000 - _ms()) > 0:
        time.sleep(remaining / 1000)
    age = _ms() - first
    denial = guard("INCREASE", "test", "instrument", None, 1)
    return Drill(lost-first, synced-lost, stopped, denial == "OBSERVER_UNHEALTHY", fresh, age)
