"""Opt-in, bounded diagnostics. No SQL, user values, paths or exception text."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter_ns


@dataclass(slots=True)
class Measurement:
    family: str
    route: str
    duration_ns: int = 0
    tables: int = 0
    rows: int = 0
    projection_bytes: int = 0
    error: str | None = None


_active = ContextVar("research_measurements", default=None)


@contextmanager
def profile_reads(capacity=2048):
    if not 1 <= capacity <= 100_000:
        raise ValueError("Invalid sample capacity")
    samples = deque(maxlen=capacity)
    token = _active.set(samples)
    try:
        yield samples
    finally:
        _active.reset(token)


def active():
    return _active.get()


@contextmanager
def measure(samples, family, route):
    entry = Measurement(family, route)
    start = perf_counter_ns()
    try:
        yield entry
    except Exception as exc:
        entry.error = type(exc.__cause__ or exc).__name__
        raise
    finally:
        entry.duration_ns = perf_counter_ns() - start
        samples.append(entry)
