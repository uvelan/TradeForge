"""One causal discovery, admission and execution policy for Midnight research."""
from collections import Counter, defaultdict
from hashlib import sha256

from .midnight_detector import detect_named, trace
from .midnight_normalized import NormalizedMinutes
from .midnight_reference import detect_reference


def consolidate(candidates, rule_version):
    """An M3 gap can have several explanations. Never shop for a passing plan."""
    groups = defaultdict(list)
    for c in candidates:
        groups[c["symbol"], c["day"], c["decision"]].append(c)
    for (symbol, day, when), group in sorted(groups.items()):
        # Each path is evaluated at the same cutoff. Prefer a veto for the
        # explanation and keep all the contributing checks in the audit.
        c = next((x for x in group if x["events"][-1]["state"] != "qualified"), group[0])
        evidence = [dict(pattern=x["pattern"], source=x["id"], gates=x["gates"],
                         arm=x["arm"], reason=x["events"][-1].get("reason")) for x in group]
        plans = {(x["branch"], x["plan"].get("entry"), x["plan"].get("stop"),
                  x["plan"].get("target")) for x in group}
        if c["events"][-1]["state"] == "qualified" and len(plans) != 1:
            c["events"].pop()
            c["gates"]["agreement"] = "CONFLICTING_PLANS"
            trace(c, when, "rejected", "CONFLICTING_PLANS")
        identity = f"{rule_version}/{symbol}/{day}/{when}/{c['branch']}"
        c.update(id=sha256(identity.encode()).hexdigest()[:20], variant="adaptive", paths=evidence)
        yield c


def discover(symbol, day, minutes, quotes, previous, cfg, rules, cutoff, calendar):
    if not isinstance(minutes, NormalizedMinutes):
        raise ValueError("Adaptive research requires verified broker history")
    args = symbol, day, minutes, quotes, previous, cfg, rules
    proposals, coverage = detect_reference(*args, cutoff, calendar)
    coverage["discovery"] = {}
    for path in cfg["named_paths"]:
        attempts, _ = detect_named(*args, "adaptive", cutoff, calendar, path=path)
        coverage["discovery"][path] = dict(Counter(c["events"][-1]["state"] for c in attempts))
        proposals.extend(c for c in attempts if "decision" in c)
    decisions = list(consolidate(proposals, rules["rule_version"]))
    coverage["merged"] = len(proposals) - len(decisions)
    return decisions, coverage
