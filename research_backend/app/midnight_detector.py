"""One forward walk of closed NY-session bars, shared by batch and replay."""
from hashlib import sha256
from statistics import median

from .fvg import gap_bounds
from .midnight_market import aggregate, stamp
from .midnight_policy import calendar_gate, impulse, plan
from .pivots import pivot_matches


def gap(a,b,c,step):
    if c.t-b.t != step or b.t-a.t != step:
        return None
    bounds=gap_bounds(a.h,a.l,c.h,c.l)
    if bounds is None:
        return None
    direction, lo, hi=bounds
    side='short' if direction=='BEARISH' else 'long'
    return dict(side=side, lo=lo, hi=hi, sources=[a.t,b.t,c.t], known=c.t+step)


def touches(z,bar,last_close):
    if z["side"] == "short":
        return last_close < z["lo"] and bar.h >= z["lo"]
    return last_close > z["hi"] and bar.l <= z["hi"]


def trace(case, when, state, reason=None):
    event = dict(at=when,state=state)
    if reason:
        event["reason"]=reason
    case["events"].append(event)


def quote_at(q, sec):
    i=int(q[:,0].searchsorted(sec*1000,side="right"))-1
    if i < 0:
        return None
    ms,bid,ask=map(int,q[i])
    return dict(row=i, ms=ms, bid=bid, ask=ask, spread=ask-bid, age_ms=sec*1000-ms)


def strict_arm(case, side, bar, prev, levels, bias, touches15, quote, cal, cfg):
    short=side=="short"
    suffix="high" if short else "low"
    eligible={n:p for n,p in levels.items() if n.endswith(suffix) and (p>=prev.c if short else p<=prev.c)}
    named=min(eligible,key=lambda n:(abs(eligible[n]-prev.c),n),default=None)
    price=eligible.get(named)
    swept=price is not None and (bar.h>price>bar.c if short else bar.l<price<bar.c)
    reaction=next((z for z in reversed(touches15) if z["side"]==side and
                   (bar.c<z["lo"] if short else bar.c>z["hi"])),None)
    case["hypothesis"]=dict(at=bar.t,side=side,level=named,price=price,bias=bias,
                            stand_aside="close beyond named extreme")
    case["sweep"]=dict(at=bar.t+180,extreme=bar.h if short else bar.l,reclaimed=swept)
    case["reaction"]=reaction
    gates=[("calendar",cal),("spread","PASS" if quote and quote["age_ms"]<=cfg["quote_max_age_ms"]
                             and quote["spread"]<=cfg["spread_max_points"] else "STALE_OR_WIDE_QUOTE"),
           ("bias","PASS" if bias==side else "MISSING_OR_CONFLICTING_BIAS"),
           ("sweep","PASS" if swept else "NO_SWEEP"),("reaction","PASS" if reaction else "NO_15M_REACTION")]
    first=next((i for i,(_,result) in enumerate(gates) if result!="PASS"),len(gates))
    case["gates"]={k:(v if i<=first else "SKIPPED") for i,(k,v) in enumerate(gates)}
    return gates[first][1] if first<len(gates) else "PASS"


def detect(symbol,day,minutes,q,previous,cfg,rules,variant,cutoff,calendar=None):
    start=stamp(day)
    first=int(q[:,0].searchsorted(start*1000))
    has_open=first<len(q) and int(q[first,0])<=cutoff*1000
    opening=minutes.get(start) if has_open else None
    close=stamp(day,rules["end_hour"])
    scan=stamp(day,rules["open_hour"])
    strict=variant=="strict"
    end=min(close,cutoff)
    result=[]
    states={}
    pivots={"high":[],"low":[]}
    bars=[]
    quarters=[]
    zones=[]
    active_zones=[]
    levels={}
    if previous:
        levels.update(previous_high=previous.h,previous_low=previous.l)
    floor=None
    missed=None
    for t in range(start,end-179,180):
        when=t+180
        b=aggregate(minutes,t,180)
        if b is None:
            missed=t
            for c in states.values():
                trace(c,when,"unresolved","MISSING_MINUTE")
            states.clear()
            break
        prev=bars[-1] if bars else b
        prior={name:[p for p in ps if p["known"]<=t] for name,ps in pivots.items()}
        touched=[z for z in active_zones if touches(z,b,prev.c)]
        active_zones=[z for z in active_zones if not (b.h>=z["lo"] and b.l<=z["hi"])
                      and not (z["side"]=="short" and b.h>=z["hi"] or z["side"]=="long" and b.l<=z["lo"])]
        if t==scan and bars:
            levels.update(asian_high=max(x.h for x in bars),asian_low=min(x.l for x in bars))
        # Resolve existing arms first. New arms cannot break and retest on their own bar.
        for side,c in list(states.items()):
            short=side=="short"
            crossed=b.c<c["swing"]["price"] if short else b.c>c["swing"]["price"]
            breached=b.h>c["extreme"] if short else b.l<c["extreme"]
            if breached:
                trace(c,when,"ambiguous" if crossed and "mss" not in c else "invalidated","ARM_EXTREME_BREACHED")
                del states[side]
                continue
            if "mss" not in c and crossed:
                history=bars[-rules["volume_lookback"]:]
                med=median(x.v for x in history) if len(history)==rules["volume_lookback"] else None
                c["mss"]=dict(at=when,bar=b.record(),broken=c["swing"]["price"])
                c["volume"]=dict(value=b.v,median=med,from_t=history[0].t if history else None,
                                 passed=med is not None and b.v>med)
                trace(c,when,"mss")
                if not c["volume"]["passed"]:
                    trace(c,when,"rejected","VOLUME_UNAVAILABLE" if med is None else "VOLUME_NOT_ABOVE_MEDIAN")
                    del states[side]
                    continue
                if strict:
                    c["impulse"]=impulse(b,history,cfg)
                    if not c["impulse"]["passed"]:
                        trace(c,when,"rejected","NO_DISPLACEMENT")
                        del states[side]
                        continue
            if "mss" not in c:
                continue
            formed=gap(bars[-2],prev,b,180) if len(bars)>=2 else None
            directional=prev.c<prev.o if short else prev.c>prev.o
            if not formed or formed["side"]!=side or not directional:
                if when>=c["mss"]["at"]+180:
                    trace(c,when,"rejected","NO_BOUND_3M_GAP")
                    del states[side]
                continue
            c["entry_gap"]=formed
            c["trigger_ids"]=[f"MSS-{c['mss']['bar']['t']}",f"FVG-{formed['sources'][0]}-{b.t}"]
            c["decision"]=when
            quote=quote_at(q,when)
            c["decision_quote"]=quote
            edge=formed["lo"] if short else formed["hi"]
            decision_levels=dict(levels)
            if t>=scan:
                decision_levels.update(london_high=max(levels.get('london_high',b.h),b.h),
                                       london_low=min(levels.get('london_low',b.l),b.l))
            decision_pivots={k:list(ps) for k,ps in prior.items()}
            window=(bars+[b])[-5:]
            if len(window)==5:
                for k in decision_pivots:
                    values=[x.h if k=='high' else x.l for x in window]
                    if pivot_matches(values,2,k.upper()):
                        decision_pivots[k].append(dict(t=window[2].t,known=when,price=values[2]))
            targets={**decision_levels,**{f"swing_{k}_{p['t']}":p["price"] for k,ps in decision_pivots.items()
                                  if k==("low" if short else "high") for p in ps}}
            opposite="low" if short else "high"
            targets={n:v for n,v in targets.items() if opposite in n}
            structural=c["sweep"]["extreme"] if strict else c["extreme"]
            c["plan"],reason=plan(side,edge,structural,targets,cfg,quote["spread"] if quote else 0)
            if strict:
                gate=calendar_gate(calendar,[symbol[:3],symbol[3:]],when,cfg["news_exclusion_minutes"])
                if gate!="PASS" or not quote or quote["age_ms"]>cfg["quote_max_age_ms"] or quote["spread"]>cfg["spread_max_points"]:
                    reason=gate if gate!="PASS" else "STALE_OR_WIDE_QUOTE"
            trace(c,when,"qualified" if reason=="PASS" else "rejected",None if reason=="PASS" else reason)
            del states[side]
        if scan<=t and when<close:
            for side in ("short","long"):
                if side in states:
                    continue
                short=side=="short"
                hits=[z for z in touched if z["side"]=="short"]
                swings=prior["low" if short else "high"]
                if short:
                    if not hits or not swings:
                        continue
                    zone=hits[-1]
                else:
                    if floor is None or b.l>=min(floor,opening.o) or len(swings)<2 or swings[-1]["price"]>=swings[-2]["price"]:
                        continue
                    zone=next((z for z in reversed(active_zones) if z["side"]=="short" and z["lo"]>b.c),None)
                swing=swings[-1]
                extreme=max([b.h]+[x.h for x in bars if x.t>=swing["t"]]) if short else b.l
                raw=f"{rules['rule_version']}/{symbol}/{day}/{variant}/{side}/{when}"
                case=dict(id=sha256(raw.encode()).hexdigest()[:20],symbol=symbol,day=str(day),
                          variant=variant,branch=side,arm=when,swing=swing,extreme=extreme,
                          midnight=opening.o,zone=zone,events=[],context=dict(levels))
                result.append(case)
                if strict:
                    hour=t//3600*3600
                    h1=aggregate(minutes,hour-7200,3600)
                    h2=aggregate(minutes,hour-3600,3600)
                    bias=None if not h1 or not h2 or h1.c==h2.c else ("long" if h2.c>h1.c else "short")
                    case["bias_bars"]=[h.record() for h in (h1,h2) if h]
                    quote=quote_at(q,t)
                    case["scan_quote"]=quote
                    cal=calendar_gate(calendar,[symbol[:3],symbol[3:]],t,cfg["news_exclusion_minutes"])
                    reason=strict_arm(case,side,b,prev,levels,bias,touched,quote,cal,cfg)
                    if reason!="PASS":
                        trace(case,when,"rejected",reason)
                        continue
                trace(case,when,"armed")
                states[side]=case
        floor=b.l if floor is None else min(floor,b.l)
        if t>=scan:
            levels["london_high"]=max(levels.get("london_high",b.h),b.h)
            levels["london_low"]=min(levels.get("london_low",b.l),b.l)
        bars.append(b)
        if len(bars)>=5:
            window=bars[-5:]
            for key in ("high","low"):
                values=[x.h if key=="high" else x.l for x in window]
                if pivot_matches(values,2,key.upper()):
                    pivots[key].append(dict(t=window[2].t,known=when,price=values[2]))
        if when%900==0:
            quarters.append(aggregate(minutes,when-900,900))
            if len(quarters)>=3:
                formed=gap(*quarters[-3:],900)
                if formed:
                    zones.append(formed)
                    active_zones.append(formed)
    if end>=close:
        for c in states.values():
            trace(c,close,"expired","SESSION_END")
    return result,dict(midnight=opening.o if opening else None,first_missing=missed,
                       bars_3m=len(bars),bars_15m=len(quarters),zones=zones)
