"""Independent alternative to candle confirmation. No access to the current outcome."""
from .midnight_forward import candidates
from .midnight_market import stamp
from .midnight_neighbours import apply_policy


def evidence(past,day,case):
    # Coordinate 5 in midnight_neighbours.vector is 4 * spread / stop distance.
    # Keep one observation per prior session to avoid repeated trades dominating.
    wide=case["plan"]["spread_risk"]>=0.10
    cutoff=stamp(day)
    dates={}
    for sample in past:
        if (sample.state=="closed" and sample.day<str(day) and sample.resolved<cutoff
                and (sample.coords[5]>=0.4)==wide):
            dates.setdefault(sample.day,sample.net)
    returns=[dates[d] for d in sorted(dates)[-10:]]
    wins=sum(r>0 for r in returns)
    # With a 2R cap, a win rate below one third plus negative realised R
    # warrants a pause once there is support across eight different days.
    return dict(wide=wide,sessions=len(returns),wins=wins,net=sum(returns),
                veto=len(returns)>=8 and wins*3<len(returns) and sum(returns)<0)


def compare_spread(control,args,past,quality):
    _,day,_,q,_,cfg,_,_,_=args
    extra=candidates(*args,control)
    apply_policy([],extra,past,day)
    quality.apply(extra,q,cfg)
    used=set()
    cases=sorted(control+extra,key=lambda c:c["decision"])
    for c in cases:
        if c["events"][-1]["state"]!="qualified":
            continue
        info=c["cohort"]=evidence(past,day,c)
        sweeps={(c["branch"],p["arm"]) for p in c["paths"]}
        reason="SWEEP_ALREADY_USED" if used & sweeps else "ADVERSE_SPREAD_HISTORY" if info["veto"] else None
        if reason:
            c["gates"]["confirmation"]=reason
            c["events"][-1]=dict(at=c["decision"],state="rejected",reason=reason)
        else:
            used.update(sweeps)
    return cases
