"""Exact, bounded cash feature reuse. Archive observations and recorded quotes have different clocks."""

from datetime import date
from functools import lru_cache
from statistics import median

from . import feature_cache, history, research_lab
from .contracts import canonical, check, digest

MINUTE = research_lab.MINUTE
VERSION = "cash-range-volume-v1"


def relative_volume(current, prior):
    """Compare a five-minute total with the median of five same-time totals."""
    if len(current) != 5 or len(prior) != 5 or any(len(day) != 5 for day in prior):
        return None
    if any(v is None or v < 0 for day in [current, *prior] for v in day):
        return None
    typical = median(sum(day) for day in prior)
    return round(sum(current) / typical, 5) if typical else None


@lru_cache(maxsize=512)
def _features(key, window, prior):
    # Only immutable tuples enter or leave this cache. A missed key may always be recomputed.
    signal = research_lab.features(window, len(window))
    same = relative_volume(tuple(b[5] for b in window[-5:]), prior)
    return tuple(signal.items()), same


def archived(session, window, cutoff, prior=()):
    check(len(window) == research_lab.WINDOW and window[-1][0] + MINUTE == cutoff
          and cutoff <= session["through"] and session["basis"] == "TRADE",
          "Incomplete archive feature window", 409)
    frozen = tuple(tuple(bar) for bar in window)
    volumes = tuple(tuple(day) for day in prior)
    check(len(volumes) in (0, 5) and all(len(day) == 5 for day in volumes), "Invalid volume warmup")
    key = dict(venue=session["venue"], symbol=session["symbol"], provider=session["provider"],
               timeframe="M1", basis=session["basis"], scale=session["scale"], clock="PUBLISHED",
               definition=VERSION, cutoff_ms=cutoff, available_ms=cutoff, warmup=len(window),
               revision=digest([session["source"], frozen]), prior_revision=digest(volumes))
    items, same = _features(canonical(key), frozen, volumes)
    values = dict(items)
    return dict(id=digest(key), key=key, signal=values, intraday_volume=values["volume_ratio"],
                same_time_volume=same)


def prior_volumes(session, feed):
    """Return five maps keyed by today's UTC minute after aligning by exchange wall time."""
    if len(feed["prior"]) != 5 or any(r["status"] != "matched" for r in feed["prior"]):
        return []
    result = []
    for row in feed["prior"]:
        raw = history.read(row["session"])
        check(raw["day"] == row["day"] and raw["day"] < session["day"]
              and all(raw[k] == session[k] for k in ("venue", "symbol", "provider", "source", "basis", "scale")),
              "Prior session changed", 409)
        delta = (date.fromisoformat(session["day"]) - date.fromisoformat(raw["day"])).days * 86_400_000
        result.append({b[0] + delta: b[5] for b in raw["bars"]})
    return result


def recorded(conn, stream, identity, *, cutoff, checkpoint, minutes=30):
    """Read a pinned publication. A bid/ask tick count cannot stand in for cash trade volume."""
    check(bool(checkpoint), "An exact recording checkpoint is required")
    snapshot = feature_cache.read(conn, stream, identity, at_ms=cutoff,
                                  checkpoint=checkpoint, minutes=minutes)
    check(snapshot["checkpoint"] == checkpoint, "Checkpoint unavailable by cutoff", 409)
    key = dict(stream=stream, instrument=identity, timeframe="M1", clock="RECEIVED",
               cutoff_ms=cutoff, warmup=minutes, revision=checkpoint, definition="recorded-quote-v1")
    closed = [bar for bar in snapshot["bars"] if bar["closed"] and bar["end_ms"] <= cutoff]
    return dict(id=digest([key, closed]), key=key, bars=closed, order_authority=False,
                same_time_volume=None, reason="NO_TRADE_VOLUME")
