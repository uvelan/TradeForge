"""Read-only challenger to the execution policy. No changes to admission or fills."""
from datetime import timedelta

from .midnight_adaptive import consolidate
from .midnight_detector import gap
from .midnight_market import aggregate, stamp
from .midnight_neighbours import apply_policy, pivot_structure
from .midnight_reference import detect_reference, structure


def evening(minutes, day):
    """Retain only intact M15 gaps since the last missing quarter of the NY evening."""
    bars, zones = [], []
    for t in range(stamp(day-timedelta(days=1),17),stamp(day),900):
        bar = aggregate(minutes,t,900)
        if bar is None:
            bars.clear()
            zones.clear()
            continue
        zones = [z for z in zones if (bar.c<=z["hi"] if z["side"]=="short" else bar.c>=z["lo"])]
        bars.append(bar)
        if len(bars)>=3:
            formed = gap(*bars[-3:],900)
            if formed:
                zones.append(formed)
    return zones


def box_break(bars, side, count):
    """Sweep of a five-bar extreme followed by a close through a three-bar range."""
    short = side=="short"
    middle,last = bars[-2:]
    if not (middle.c<middle.o if short else middle.c>middle.o):
        return
    box=bars[-5:-2]
    anchor=max(box,key=lambda b:b.h if short else -b.l)
    before=[b for b in bars if b.t<anchor.t][-count:]
    if len(before)!=count:
        return
    extreme=anchor.h if short else anchor.l
    level=max(b.h for b in before) if short else min(b.l for b in before)
    if not (extreme>level>last.c if short else extreme<level<last.c):
        return
    pivot=max(box,key=lambda b:-b.l if short else b.h)
    price=pivot.l if short else pivot.h
    broken=next((b for b in (middle,last) if (b.c<price if short else b.c>price)),None)
    if broken:
        return dict(price=price,t=pivot.t,known=middle.t),broken,anchor,extreme,level


def candidates(symbol,day,minutes,quotes,previous,cfg,rules,cutoff,calendar,control):
    zones=evening(minutes,day)
    proposals=[]
    for match in (structure,pivot_structure,box_break):
        if not zones and match!=box_break:
            continue
        cases,_=detect_reference(symbol,day,minutes,quotes,previous,cfg,rules,cutoff,calendar,
                                 match_structure=match,initial_zones=zones)
        for c in cases:
            if match!=box_break and c["zone"]["known"]>stamp(day):
                continue
            # Never replace any existing decision, including a blocked one.
            if any(b["decision"]==c["decision"] or
                   (b["decision"]<c["decision"] and b["branch"]==c["branch"]
                    and any(p["arm"]==c["arm"] for p in b["paths"])) for b in control):
                continue
            c["discovery"]=match.__name__
            c["pattern"]="pivot_"+c["pattern"]
            proposals.append(c)
    return list(consolidate(proposals,rules["rule_version"]+"/forward"))


def held_break(case,minutes):
    """Require the decision candle to hold the break and half the displacement body."""
    last=aggregate(minutes,case["decision"]-180,180)
    if last is None:
        return False
    direction=1 if case["branch"]=="long" else -1
    impulse=case["mss"]["bar"]
    return (direction*(last.c-case["swing"]["price"])>0 and
            direction*(2*last.c-impulse["o"]-impulse["c"])>=0)


def challenge(control,args,past,quality):
    """Input is a fresh copy of phase 5 decisions, before simulation."""
    symbol,day,m,q,previous,cfg,rules,cutoff,cal=args
    extra=candidates(*args,control)
    apply_policy([],extra,past,day)
    quality.apply(extra,q,cfg)
    used=set()
    decisions=sorted(control+extra,key=lambda c:c["decision"])
    for c in decisions:
        if c["events"][-1]["state"]!="qualified":
            continue
        sweeps={(c["branch"],p["arm"]) for p in c["paths"]}
        reason=None
        if sweeps & used:
            reason="SWEEP_ALREADY_USED"
        elif not held_break(c,m):
            reason="BREAK_NOT_HELD"
        if reason:
            c["gates"]["confirmation"]=reason
            c["events"][-1]=dict(at=c["decision"],state="rejected",reason=reason)
        else:
            used.update(sweeps)
    return decisions
