"""V5-only previous-day reconstruction and causal, broker-specific volume checks."""
from datetime import timedelta
import json
from statistics import median

from .midnight_market import Bar, aggregate, previous_fx_day, stamp


class NormalizedMinutes(dict):
    """Current tick minutes with a separate previous-day audit and historical count reader."""

    def __init__(self, minutes, evidence, reference):
        super().__init__(minutes)
        self.evidence = evidence
        self.reference = reference


def read_evidence(raw, feed, manifest_hash):
    doc = json.loads(raw)
    if (doc["schema"] != 1 or doc["feed"] != feed or doc["quote_manifest_sha256"] != manifest_hash
            or not isinstance(doc["sessions"], dict)):
        raise ValueError("Prior-minute evidence does not belong to these quotes")
    return doc["sessions"]


def reconstruct(minutes, start, end, record):
    merged = dict(minutes)
    extra = record["extra"]
    if extra and record["status"] != "verified":
        raise ValueError("Unverified M1 supplement")
    for item in extra:
        if len(item) != 6 or any(type(x) is not int for x in item):
            raise ValueError("Invalid prior M1 row")
        t, o, h, l, c, n = item
        if (not start <= t < end or t % 60 or t in merged or n <= 0
                or not 0 < l <= min(o, c) <= max(o, c) <= h):
            raise ValueError("Conflicting or out-of-scope prior M1 row")
        merged[t] = Bar(*item)
    return previous_fx_day(merged, start, end)


def slot_reference(market, day, bar_time, cfg):
    offset = bar_time - stamp(day)
    if offset < 0 or offset >= 5 * 3600 or offset % 180:
        raise ValueError("Invalid NY slot")
    counts = []
    d = day
    for _ in range(cfg["slot_weekdays"]):
        d -= timedelta(days=1)
        while d.weekday() > 4:
            d -= timedelta(days=1)
        prior = aggregate(market.load(d)[1], stamp(d) + offset, 180)
        if prior is not None and prior.v > 0:
            counts.append(prior.v)
    return len(counts), median(counts) if len(counts) >= cfg["slot_minimum"] else None


def check_volume(volume, minutes, bar_time, cfg):
    if not isinstance(minutes, NormalizedMinutes):
        raise ValueError("V5 requires broker-bound volume history")
    count, reference = minutes.reference(bar_time, cfg)
    passed = volume["passed"]
    volume.update(raw_passed=passed, slot_sessions=count, slot_median=reference,
                  relative=volume["value"] / reference if reference else None,
                  passed=bool(passed and reference and volume["value"] > reference))
    if not passed:
        return "VOLUME_UNAVAILABLE" if volume["median"] is None else "VOLUME_NOT_ABOVE_MEDIAN"
    if not reference:
        return "SLOT_HISTORY_UNAVAILABLE"
    return None if volume["passed"] else "VOLUME_NOT_ABOVE_SLOT_MEDIAN"


def session(market, day):
    if market.verified_minutes is None or not market.rollover:
        raise ValueError("V5 requires pinned M1 evidence and the NY rollover policy")
    quotes, minutes, previous = market.session(day, external=True)
    close = day - timedelta(days=3 if day.weekday() == 0 else 1)
    opening = close - timedelta(days=1)
    record = market.verified_minutes.get(f"{market.symbol}/{day}")
    if not record:
        raise ValueError("Missing prior-day M1 assessment")
    available = previous is not None
    if record["extra"]:
        prior = market.load(opening)[1] | market.load(close)[1]
        previous = reconstruct(prior, stamp(opening, 17), stamp(close, 17), record)
    evidence = dict(status=record["status"], added_minutes=len(record["extra"]),
                    original=available, complete=previous is not None)
    return quotes, NormalizedMinutes(minutes, evidence, lambda t, cfg: slot_reference(market, day, t, cfg)), previous
