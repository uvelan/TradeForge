"""Isolated synthetic observer exercise. Never starts a live worker or contacts a provider."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ...paper_authority import ACTIONS, Grant, Guard, State
from ..receipts._checks import check


@dataclass(frozen=True)
class Drill:
    cadence_ms: int
    incident_ms: int
    observer_stopped: bool
    writer_fenced: bool


def drill(path: Path) -> Drill:
    """Measure a real one-second poll and sync a local feed-loss receipt independently of the writer."""
    def ms() -> int:
        return time.monotonic_ns() // 1_000_000

    def observe() -> tuple[int, int, int]:
        first = ms()
        time.sleep(1)
        # The second synthetic observation loses its feed. Record before the observer exits.
        lost = ms()
        with path.open("xb") as log:
            log.write(json.dumps(dict(event="FEED_LOST", detected_ms=lost)).encode())
            log.flush()
            os.fsync(log.fileno())
        return first, lost, ms()

    with ThreadPoolExecutor(max_workers=1) as observer:
        first, lost, synced = observer.submit(observe).result(timeout=7)
    check(json.loads(path.read_bytes()) == dict(event="FEED_LOST", detected_ms=lost), "missing incident")
    # Isolate the writer health check from feed loss. Its independent clock reaches the
    # five-second fence with no further observer callbacks and otherwise valid grants.
    state = State("test", "session", "policy", "fake", 1, ("instrument",),
                  tuple(Grant(a, 1, first, lost+60_000) for a in ACTIONS), (), lost, True)
    guard = Guard(state, lambda: state, lambda: lost+5000, protection_only=False)
    denial = guard("INCREASE", "test", "instrument", None, 1)
    return Drill(lost-first, synced-lost, True, denial == "OBSERVER_UNHEALTHY")
