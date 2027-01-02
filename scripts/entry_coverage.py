"""Reconcile India coverage against the model's control group and session inventory."""

from collections import Counter, deque
from datetime import datetime

from research_backend.app.markets.contracts import IST
from scripts.entry_forecast import control_digest
from scripts.execution_learning import canonical
from scripts.india_cost_study import SLOTS


def quarantined(rows):
    excluded = set()
    for item in rows:
        at = datetime.fromisoformat(item["at"])
        if at.tzinfo is None:
            raise ValueError("Missing quarantine timezone")
        excluded.add((item["symbol"], at.astimezone(IST).date().isoformat()))
    return excluded


def check_counts(actual, expected, *, exact=True):
    if (
        not isinstance(actual, dict)
        or (exact and actual.keys() != expected.keys())
        or any(type(actual.get(k)) is not int or actual[k] != n for k, n in expected.items())
    ):
        raise ValueError("Changed cash coverage counts")


def verify_cash_coverage(result, meta):
    c = result["coverage"]
    ids = c.get("instrument_ids")
    sessions = c.get("sessions")
    control = c["control"]
    venue = result["venue"]
    start = meta["test"]
    if (
        not isinstance(ids, dict)
        or not isinstance(sessions, dict)
        or venue not in ("NSE", "BSE")
        or venue != meta["venue"]
        or not canonical(start)
        or c["symbols"] != sorted(ids)
        or control != sorted(set(control))
        or not set(control) <= ids.keys()
        or control_digest({s: ids[s] for s in control}) != meta["control_digest"]
    ):
        raise ValueError("Changed cash control or session inventory")
    control_digest(ids)
    dates = sorted(sessions)
    test = [d for d in dates if d >= start]
    slots = c["peer_slots"]
    if (
        not all(map(canonical, dates))
        or not test
        or test[0][:7] != start[:7]
        or sorted(slots) != test
        or (venue == "NSE" and len(dates) - len(test) < 20)
    ):
        raise ValueError("Invalid cash coverage period")
    excluded = quarantined(c["quarantine"])
    if any(s not in ids or s in sessions.get(d, {}) for s, d in excluded):
        raise ValueError("Inconsistent quarantine")
    history = deque(maxlen=20)
    counts = dict(
        expected=0,
        missing=0,
        priced=0,
        warmup_expected=0,
        warmup_missing=0,
        warmup_quarantined=sum(d in sessions and d < start for _, d in excluded),
        test_quarantined=sum(d in sessions and d >= start for _, d in excluded),
    )
    supported = dict(narrow=0, wide=0)
    chosen = {
        kind: {r["day"]: r for r in result[source]}
        for kind, source in (("narrow", "narrow_choices"), ("wide", "decisions"))
    }
    if any(choices.keys() - slots.keys() for choices in chosen.values()):
        raise ValueError("Choice outside test coverage")
    for d in dates:
        state = sessions[d]
        if not isinstance(state, dict) or not state.keys() <= ids.keys():
            raise ValueError("Unknown cash listing")
        active = {s: mask for s, mask in state.items() if mask is not None}
        if any(type(mask) is not str or len(mask) != len(SLOTS) or set(mask) - {"0", "1"} for mask in active.values()):
            raise ValueError("Invalid eligibility mask")
        prefix = "warmup_" if d < start else ""
        counts[prefix + "expected"] += len(ids)
        counts[prefix + "missing"] += len(ids) - len(state)
        if d >= start:
            counts["priced"] += len(active)
            eligible = set.intersection(*history) if venue == "NSE" else ids.keys()
            if any("1" in mask and s not in eligible for s, mask in active.items()):
                raise ValueError("Missing NSE history")
            threshold = 1 if venue == "NSE" else 6
            daily = {}
            for arm, names in (("narrow", control), ("wide", ids)):
                peers = Counter(i for s in names if s in active for i, bit in enumerate(active[s]) if bit == "1")
                daily[arm] = sum(n >= threshold for n in peers.values())
                supported[arm] += int(daily[arm] > 0)
                if choice := chosen[arm].get(d):
                    m, s = choice["minute"], choice["symbol"]
                    if (
                        type(m) is not int
                        or m not in SLOTS
                        or s not in names
                        or s not in active
                        or active[s][SLOTS.index(m)] != "1"
                        or peers[SLOTS.index(m)] < threshold
                    ):
                        raise ValueError("Unsupported cash choice")
            check_counts(slots[d], daily)
        elif any("1" in mask for mask in active.values()):
            raise ValueError("Unexpected warmup eligibility")
        history.append(set(active))
    check_counts(c, counts, exact=False)
    check_counts(c["supported"], supported)
    if not all(supported.values()):
        raise ValueError("Missing peer coverage")
