"""Phase 3 research branches. Keep one attempt per original CRT window."""
from dataclasses import asdict

from . import crt_entries, crt_peers
from .three_candle_crt import EXIT_LEAD, execute, find_confirmation

VERSION = "MYTREADE_CRT_CONFLUENCE_2"
CHILD = {"H4/M15": 180, "D1/H1": 300}
KINDS = ("LEVEL", *crt_entries.KINDS)
FIELDS = ("session", "start", "direction", "key_time", "key", "first", "raid", "stop", "target")


def blocked(base, reason, **context):
    clean = {k: base[k] for k in FIELDS}
    return {kind: dict(clean, status=reason, intermediate=base.get("confirmed"), **context)
            for kind in KINDS}


def gate(base, cases, proof):
    if proof["reason"] != "passed":
        return blocked(base, proof["reason"], smt=proof)
    return {k: dict(case, smt=proof) for k, case in cases.items()}


def parent_gap(high, side, duration):
    """Gap known before C1, untested until C1 or C2 and defended on close."""
    for i in range(len(high)-3, 1, -1):
        trio = high[i-2:i+1]
        if trio[2].t-trio[0].t != 2*duration:
            continue
        gap = next(crt_entries.formations(trio, duration, {}), None)
        if not gap or gap.side != side or any(gap.touched(b) for b in high[i+1:-2]):
            continue
        edge = gap.lower if side == 1 else gap.upper
        if (any(b.l <= gap.upper and b.h >= gap.lower for b in high[-2:])
                and all(side*(b.c-edge) >= 0 for b in high[-2:])):
            return asdict(gap)
    return None


def parent_touch(variants, bars, step, side):
    """First defended return to a previously published middle-frame zone."""
    zones = [variants[k]["zone"] for k in ("OB", "FVG") if "zone" in variants[k]]
    for bar in bars:
        for z in list(zones):
            if z["formed"] > bar.t:
                continue
            edge = z["lower"] if side == 1 else z["upper"]
            if side*(bar.c-edge) < 0:
                zones.remove(z)
            elif bar.l <= z["upper"] and bar.h >= z["lower"]:
                return dict(parent_zone=z, touched=bar.t+step)
    return None


def refine(pattern, base, child, duration, mode, **context):
    prior, bars, quotes, step, gap_at = child
    after = context.get("touched", base["confirmed"])
    trigger = find_confirmation(pattern, prior, bars, base["start"], duration, step, mode,
                                gap_at, after=after)
    trigger["session"] = base["session"]
    if "confirmed" not in trigger:
        return blocked(base, trigger["status"], **context)
    # A fresh entry zone must originate from a child impulse after the gate.
    steps = ((bar, [z for z in zones if z.impulse >= after or z.failed is not None])
             for bar, zones in crt_entries.zone_steps(prior, bars, base["start"], step))
    variants = crt_entries.compare(trigger, steps, quotes, duration, step, gap_at)
    variants["LEVEL"] = execute(trigger, quotes, (base["start"]+duration-EXIT_LEAD)*1000, gap_at)
    return {k: dict(case, intermediate=base["confirmed"], **context) for k, case in variants.items()}


def compare(pattern, high, prior, bars, duration, step, mode, base, variants, child, peers):
    meta, reference, peer = peers
    names = ["MTF", "NESTED"] + (["SMT", "BOTH"] if meta["available"] else [])
    if "confirmed" not in base:
        return {name: {kind: dict(base) for kind in KINDS} for name in names}
    results = {"MTF": refine(pattern, base, child, duration, mode)}
    gap = parent_gap(high, pattern.side, duration)
    if not gap:
        results["NESTED"] = blocked(base, "no_parent_gap")
    else:
        deadline = base["start"] + duration - EXIT_LEAD
        eligible = (bar for bar in child[1] if bar.t+child[3] < deadline)
        touch = parent_touch(variants, eligible, child[3], pattern.side)
        if touch:
            results["NESTED"] = refine(pattern, base, child, duration, mode, range_gap=gap, **touch)
        else:
            interrupted = child[4] is not None and child[4] < deadline*1000
            results["NESTED"] = blocked(base, "data_gap" if interrupted else "no_parent_touch", range_gap=gap)
    if meta["available"]:
        proof = crt_peers.check(base, prior, bars, step, reference, peer)
        results["SMT"] = gate(base, dict(LEVEL=base, **variants), proof)
        results["BOTH"] = gate(base, results["MTF"], proof)
    return results


def summary(cases, baseline, original):
    stats = crt_entries.comparison_summary(cases, baseline)
    same = crt_entries.comparison_summary(cases, original)
    stats.update(armed=sum("entry" in c and c["status"] != "invalid_geometry" for c in cases),
                 same_entry_closed=same["matched_closed"], same_entry_delta_r=same["matched_delta_r"])
    return stats
