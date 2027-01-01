"""Process-local measurements for one market. No identifiers, labels or event history.

Count each eligible case once at admission. Measure
each actual model dispatch (including retries) with stage "model", then record
its classified result. A cache hit or a missing provider needs no dispatch.
These observational counters grant no authority and cannot enforce budgets.
"""

from bisect import bisect_left
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
from time import monotonic_ns
from typing import Literal, TypedDict, get_args

Market = Literal["INDIA", "FX"]

Event = Literal[
    "eligible_cases",
    "completions",
    "structured_failures",
    "timeouts",
    "cache_hits",
    "missing_providers",
    "accepted_evidence",
    "changed_decisions",
    "not_requested",
    "no_qualifying_setup",
    "unavailable",
    "expired",
]
Stage = Literal["reader", "case", "model"]

# Disjoint bins with inclusive upper bounds, followed by one overflow bin.
BOUNDS_MS = (1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000, 120000)
_BOUNDS_NS = tuple(bound * 1_000_000 for bound in BOUNDS_MS)
_MAX = 2**63 - 1


class _Latency(TypedDict):
    samples: int
    total_ns: int
    max_ns: int
    clock_errors: int
    bins: list[int]


class EvidenceMetrics:
    """One instance per local profile. Snapshots are detached, aggregate-only values."""

    def __init__(self, market: Market):
        if type(market) is not str or market not in get_args(Market):
            raise ValueError("Unknown market")
        self._market = market
        self._lock = Lock()
        self._saturated = False
        self._counts = dict.fromkeys((*get_args(Event), "model_requests"), 0)
        self._latency: dict[str, _Latency] = {
            stage: _Latency(samples=0, total_ns=0, max_ns=0, clock_errors=0, bins=[0] * (len(_BOUNDS_NS) + 1))
            for stage in get_args(Stage)
        }

    def _check(self, market: Market):
        if type(market) is not str or market != self._market:
            raise PermissionError("Wrong metrics scope")

    def _bounded(self, value: int) -> int:
        if value > _MAX:
            self._saturated = True
            return _MAX
        return value

    def record(self, market: Market, event: Event) -> None:
        """Increment a fixed counter. Pass no payload, exception or provider name."""
        self._check(market)
        if type(event) is not str or event not in get_args(Event):
            raise ValueError("Unknown evidence event")
        with self._lock:
            self._counts[event] = self._bounded(self._counts[event] + 1)

    @contextmanager
    def measure(self, market: Market, stage: Stage) -> Iterator[None]:
        """Time successful and failed attempts. The caller classifies the outcome."""
        self._check(market)
        if type(stage) is not str or stage not in self._latency:
            raise ValueError("Unknown evidence stage")
        if stage == "model":
            with self._lock:
                self._counts["model_requests"] = self._bounded(self._counts["model_requests"] + 1)
        start = monotonic_ns()
        try:
            yield
        finally:
            elapsed = monotonic_ns() - start
            with self._lock:
                row = self._latency[stage]
                if elapsed < 0:
                    row["clock_errors"] = self._bounded(row["clock_errors"] + 1)
                else:
                    index = bisect_left(_BOUNDS_NS, elapsed)
                    row["bins"][index] = self._bounded(row["bins"][index] + 1)
                    row["samples"] = self._bounded(row["samples"] + 1)
                    row["total_ns"] = self._bounded(row["total_ns"] + elapsed)
                    row["max_ns"] = self._bounded(max(row["max_ns"], elapsed))

    def snapshot(self, market: Market) -> dict:
        self._check(market)
        with self._lock:
            return dict(
                market=self._market,
                saturated=self._saturated,
                counts=self._counts.copy(),
                bounds_ms=BOUNDS_MS,
                latency={key: dict(row, bins=tuple(row["bins"])) for key, row in self._latency.items()},
            )
