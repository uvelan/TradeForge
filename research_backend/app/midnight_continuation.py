"""Midnight continuation research. Scores use pre-decision features and earlier NY days."""
from dataclasses import dataclass
from math import sqrt

import numpy as np

from .midnight_market import aggregate, stamp
from .midnight_quality import snapshot
from .midnight_cohort import evidence
from .midnight_forward import candidates, held_break
from .midnight_neighbours import apply_policy


@dataclass(frozen=True)
class Observation:
    day: str
    decision: int
    resolved: int
    coords: tuple
    touch: bool
    continuation: bool | None


def features(q, minutes, decision, side, plan, cfg):
    """Sign-normalized gap, wick, retreat, distance and recent quote activity."""
    risk=plan.get("risk",0)
    if not 0<risk<=cfg["maximum_risk_points"]:
        return None
    f=snapshot(q,decision,cfg)
    if not f or f["spread"]/risk>cfg["spread_max_risk_fraction"]:
        return None
    left,impulse,last=(aggregate(minutes,decision-i*180,180) for i in (3,2,1))
    if not left or not impulse or not last:
        return None
    buy=side=="long"
    sign=1 if buy else -1
    edge=last.l if buy else last.h
    far=left.h if buy else left.l
    gap=sign*(edge-far)
    if gap<=0 or edge!=plan["entry"]:
        return None
    width=max(1,last.h-last.l)
    close_location=(last.c-last.l if buy else last.h-last.c)/width
    retreat=sign*(impulse.c-last.c)/risk
    distance=sign*((f["ask"] if buy else f["bid"])-edge)/risk
    # Each coordinate has a fixed range. No scaling from test-period rows.
    shape=(min(1,gap/risk),min(1,abs(impulse.c-impulse.o)/risk),
           close_location,max(0,min(1,0.5+retreat)),min(1,risk/200))
    flow=(min(1,f["ticks"]/120),f["age_ms"]/cfg["quote_max_age_ms"],
          f["spread"]/risk/cfg["spread_max_risk_fraction"],max(0,min(1,distance)))
    return shape+flow,far


def observe(q,m,day,decision,side,plan,cfg):
    """Offline market labels, never order instructions. Censor incomplete horizons."""
    feature=features(q,m,decision,side,plan,cfg)
    if feature is None:
        return None
    coords,far=feature
    buy=side=="long"
    sign=1 if buy else -1
    risk,entry=plan["risk"],plan["entry"]
    ms=q[:,0]
    end=stamp(day,5)
    until=min(end,decision+180)*1000
    if ms[-1]<until:
        return None
    a,b=map(int,ms.searchsorted([decision*1000+1,until]))
    active=q[a:b]
    gaps=np.diff(ms[a-1:b])
    spread=active[:,2]-active[:,1]
    invalid=(gaps>cfg["quote_max_age_ms"])|(spread>cfg["spread_max_points"])|(
        spread>risk*cfg["spread_max_risk_fraction"])|(spread<0)
    hit=sign*(active[:,2 if buy else 1]-entry)<=0
    first=np.flatnonzero(hit|invalid)
    if not len(first) or invalid[first[0]]:
        return Observation(str(day),decision,until//1000,coords,False,None)
    i=a+int(first[0])
    limit=min(end*1000,int(ms[i])+900000)
    if ms[-1]<limit:
        return None
    j=int(ms.searchsorted(limit,side="right"))
    # Evaluate continuation using the executable exit side. A completed M3
    # breach takes precedence over favorable movement on the following tick.
    path=q[i:j]
    prices=path[:,1 if buy else 2]
    movement=sign*(prices-entry)
    boundaries=np.r_[False,np.diff(path[:,0]//180000)>0]
    failed=(movement<=-risk)|(boundaries&(sign*(np.roll(path[:,1],1)-far)<0))
    reached=movement*2>=risk
    endings=np.flatnonzero(failed|reached)
    k=int(endings[0]) if len(endings) else len(path)-1
    intervals=np.diff(path[:k+1,0])
    if np.any(intervals>60000) or (not len(endings) and limit-int(path[-1,0])>60000):
        return None
    resolved=(int(path[k,0]) if len(endings) else limit)//1000
    return Observation(str(day),decision,resolved,coords,True,bool(len(endings) and reached[k] and not failed[k]))


def estimate(rows, target, day, follow):
    # Take one nearest match per earlier session. Match microstructure for
    # touch probability and price geometry for continuation after a touch.
    daily={}
    today=str(day)
    start=stamp(day)
    for r in rows:
        if r.day>=today or r.resolved>=start or (follow and r.continuation is None):
            continue
        distance=sum((r.coords[i]-target[i])**2 for i in (range(5) if follow else range(5,9)))
        if r.day not in daily or distance<daily[r.day][0]:
            daily[r.day]=(distance,int(r.continuation if follow else r.touch))
    k=min(32,len(daily))
    base=(sum(y for _,y in daily.values())+1)/(len(daily)+2)
    if k<20:
        return dict(days=k,probability=None,background=None,weak=False)
    ranked=sorted(daily,key=lambda d:(daily[d][0],d))
    hits=sum(daily[d][1] for d in ranked[:k])
    prob=(hits+4*base)/(k+4)
    # One-sided Wilson upper bound as a conservative abstention heuristic.
    z=1.645
    upper=(hits+z*z/2+z*sqrt(hits*(1-hits/k)+z*z/4))/(k+z*z)
    return dict(days=k,probability=prob,background=base,weak=upper<base)


def predict(rows,coords,day):
    touch=estimate(rows,coords,day,False)
    follow=estimate(rows,coords,day,True)
    supported=all(x["probability"] is not None for x in (touch,follow))
    return dict(liquidity=touch,continuation=follow,
                entry_score=touch["probability"]*follow["probability"] if supported else None,
                supported=supported,above_average=supported and all(
                    x["probability"]>=x["background"] for x in (touch,follow)))


def select(control,args,past,quality,rows):
    """Preserve all control vetoes. Additional setups require positive support."""
    _,day,m,q,_,cfg,_,_,_=args
    extra=candidates(*args,control)
    apply_policy([],extra,past,day)
    quality.apply(extra,q,cfg)
    cases=sorted(control+extra,key=lambda c:c["decision"])
    used=set()
    for c in cases:
        if c["events"][-1]["state"]!="qualified":
            continue
        new=bool(c.get("discovery"))
        sweeps={(c["branch"],p["arm"]) for p in c["paths"]}
        f=features(q,m,c["decision"],c["branch"],c["plan"],cfg)
        reason=None
        if not f:
            reason="INVALID_FEATURES"
        else:
            forecast=c["forecast"]=predict(rows,f[0],day)
            if used & sweeps:
                reason="SWEEP_ALREADY_USED"
            elif new and not held_break(c,m):
                reason="BREAK_NOT_HELD"
            elif new and evidence(past,day,c)["veto"]:
                reason="ADVERSE_SPREAD_HISTORY"
            elif forecast["liquidity"]["weak"]:
                reason="LOW_RETEST_SUPPORT"
            elif forecast["continuation"]["weak"]:
                reason="WEAK_CONTINUATION"
            elif new and not forecast["above_average"]:
                reason="INSUFFICIENT_ENTRY_SUPPORT"
        if reason:
            c["gates"]["continuation"]=reason
            c["events"][-1]=dict(at=c["decision"],state="rejected",reason=reason)
        else:
            used.update(sweeps)
    return cases
