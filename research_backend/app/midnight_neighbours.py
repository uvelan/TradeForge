"""Causal neighbour estimates and optional shadow discovery for Adaptive Midnight.

This module never places orders. The training population is the frozen adaptive
study, including its passes and missed fills, never the shadow policy's output.
"""
from dataclasses import dataclass
from datetime import date
import json
from math import log1p
from statistics import fmean

from .midnight_adaptive import consolidate
from .midnight_market import stamp
from .midnight_reference import detect_reference
from .pivots import pivot_matches


def pivot_structure(bars, side, count):
    """Require a reclaim and the first close through a confirmed five-bar swing."""
    short = side == "short"
    middle, last = bars[-2:]
    if not (middle.c < middle.o if short else middle.c > middle.o):
        return
    # The pivot and its two right candles must all precede the impulse.
    prior = bars[:-2]
    anchor = max(prior[-count:], key=lambda b: b.h if short else -b.l)
    before = [b for b in prior if b.t < anchor.t][-count:]
    if len(before) != count:
        return
    level = max(b.h for b in before) if short else min(b.l for b in before)
    extreme = anchor.h if short else anchor.l
    if not (extreme > level > last.c if short else extreme < level < last.c):
        return
    for i in range(len(prior)-3, max(1,len(prior)-2*count-1), -1):
        if prior[i].t >= anchor.t:
            continue
        prices = [b.l if short else b.h for b in prior[i-2:i+3]]
        if not pivot_matches(prices, 2, "LOW" if short else "HIGH"):
            continue
        price = prices[2]
        def crossed(b):
            return b.c < price if short else b.c > price
        if any(crossed(b) for b in prior[i+1:]):
            return
        broken = middle if crossed(middle) else last if crossed(last) else None
        if broken:
            swing = dict(price=price, t=prior[i].t, known=prior[i+2].t+180)
            return swing, broken, anchor, extreme, level
        return


def additional(symbol, day, minutes, quotes, previous, cfg, rules, cutoff, calendar, baseline):
    proposals, _ = detect_reference(symbol,day,minutes,quotes,previous,cfg,rules,cutoff,calendar,
                                    match_structure=pivot_structure)
    extras = []
    for c in proposals:
        # Only earlier or simultaneous decisions can consume a sweep or a slot.
        if any(b["decision"] == c["decision"] or
               (b["decision"] < c["decision"] and b["branch"] == c["branch"] and
                any(p["arm"] == c["arm"] for p in b["paths"])) for b in baseline):
            continue
        c["pattern"] = "pivot_" + c["pattern"]
        extras.append(c)
    return list(consolidate(extras, rules["rule_version"]+"/pivot"))


def vector(features, pattern, side, minute):
    """Bounded coordinates with fixed scales. Never fit scaling on future rows."""
    vol = features["volume"]
    imp = features["impulse"]
    gap = features["entry_gap"]
    risk = features["plan"].get("risk",0)
    spread = (features.get("decision_quote") or {}).get("spread",15)
    return (int(side=="long"), int(pattern.removeprefix("pivot_")=="range_reversal"),
            minute/180, min(1,log1p(vol.get("relative") or 0)/2),
            min(1,imp["body"]/max(1,imp["width"])),
            min(1,spread/max(1,risk)*4), min(1,risk/200),
            min(1,(gap["hi"]-gap["lo"])/max(1,risk)))


@dataclass(frozen=True)
class Sample:
    day: str
    resolved: int
    coords: tuple
    state: str
    net: float | None


def history(conn, pin, symbol, before, rules):
    rows = conn.execute("""SELECT day,decision,pattern,side,features,state,net_r,resolved_at
        FROM midnight_observations JOIN midnight_outcomes USING(run_id,case_id)
        JOIN midnight_learning_runs USING(run_id)
        WHERE run_id=? AND workflow='adaptive' AND symbol=? AND day<? AND resolved_at<?
        AND day<>? AND state IN ('closed','unfilled','rejected') ORDER BY decision,case_id""",
        (pin["id"], symbol, before.isoformat(), stamp(before), rules["reference"]))
    result = []
    for r in rows:
        minute = (r["decision"]-stamp(date.fromisoformat(r["day"]),2))//60
        coords = vector(json.loads(r["features"]),r["pattern"],r["side"],minute)
        result.append(Sample(r["day"],r["resolved_at"],coords,r["state"],r["net_r"]))
    return result


def estimate(samples, day, case):
    midnight = stamp(day)
    cutoff = day.isoformat()
    target = vector(case,case["pattern"],case["branch"],(case["decision"]-stamp(day,2))//60)
    def distance(row):
        return sum((a-b)**2 for a,b in zip(row.coords,target))
    prior = sorted((s for s in samples if s.day<cutoff and s.resolved<midnight),key=distance)
    near = prior[:50]
    # Only use same-direction neighbours at a bounded distance for outcome inference.
    eligible = [s for s in prior if s.state!="rejected" and distance(s)<1]
    orders = eligible[:20]
    closed = [s.net for s in eligible if s.state=="closed"][:8]
    losses = sum(v<0 for v in closed)
    mean = fmean(closed) if closed else None
    veto = len(closed)>=6 and losses*4>=3*len(closed) and mean<=-0.25
    return dict(history=len(prior), nearby=len(near), passed=sum(s.state!="rejected" for s in near),
                orders=len(orders), fills=sum(s.state=="closed" for s in orders),
                closed=len(closed), losses=losses, mean_r=mean, veto=veto,
                supported=len(near)==50 and len(orders)>=3)


def apply_policy(baseline, extras, samples, day):
    """Mutate only fresh simulation candidates before quote execution."""
    used = set()
    decisions = sorted([*baseline,*extras],key=lambda c:c["decision"])
    for c in decisions:
        info = c["learning"] = estimate(samples, day, c)
        new = c["pattern"].startswith("pivot_")
        sweeps = {(c["branch"],p["arm"]) for p in c["paths"]}
        if c["events"][-1]["state"]!="qualified":
            info["action"]="risk_block"
            continue
        reason = None
        if sweeps & used:
            reason = "SWEEP_ALREADY_USED"
        elif info["veto"]:
            reason = "ADVERSE_HISTORY"
        elif new and not info["supported"]:
            reason = "INSUFFICIENT_HISTORY"
        if reason:
            c["events"][-1] = dict(state="rejected",at=c["decision"],reason=reason)
            c["gates"]["learning"] = reason
            info["action"] = "skip"
        else:
            info["action"] = "additional" if new else "retain"
            if new:
                used.update(sweeps)
    return decisions
