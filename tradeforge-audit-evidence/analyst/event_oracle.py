"""Independent event cases over published bid candles."""
from decimal import Decimal as D
from itertools import pairwise
from oracle import dump, read_market, stamp, utc


def bar(row):
    return dict(row, time=utc(row["time"]))


def cutoff(rows, i):
    return utc(rows[i]["time"] + 300)


def clock(s):
    return stamp(f"2026-11-{s}Z")


def session(rows, start, end):
    span = [r for r in rows if start <= r["time"] < end]
    if not span:
        return {"bars":0,"expected":(end-start)//300}
    return {
        "start":utc(start),"end":utc(end),"bars":len(span),"expected":(end-start)//300,
        "missing_opens":[utc(t) for t in sorted(set(range(start,end,300))-{r["time"] for r in span})],
        "open_bar":bar(span[0]),"close_bar":bar(span[-1]),
        "high_bar":bar(max(span,key=lambda r:r["high"])),"low_bar":bar(min(span,key=lambda r:r["low"])),
    }


def gaps(rows):
    found = {"bullish": [], "bearish": [], "equality_near_misses":[]}
    for i,(a,b,c) in enumerate(zip(rows,rows[1:],rows[2:]),2):
        if i < 96 or i >= 192:
            continue
        if a["high"] == c["low"] or a["low"] == c["high"]:
            found["equality_near_misses"].append({"sources":[bar(x) for x in (a,b,c)],"cutoff":cutoff(rows,i)})
        if a["high"] < c["low"]:
            direction, lo, hi = "bullish",a["high"],c["low"]
        elif c["high"] < a["low"]:
            direction, lo, hi = "bearish",c["high"],a["low"]
        else:
            continue
        case = {"sources":[bar(x) for x in (a,b,c)],"anchor":utc(c["time"]),"before":cutoff(rows,i-1),
                "formation":cutoff(rows,i),"next":cutoff(rows,i+1),"low":lo,"high":hi,"width":hi-lo,
                "width_bps":10000*(hi-lo)/lo,"revisions":{}}
        for mitigation in ("wick","close"):
            prior = D(0)
            revisions = []
            for j,r in enumerate(rows[i+1:],i+1):
                bull = direction=="bullish"
                x = r["close"] if mitigation=="close" else r["low" if bull else "high"]
                full_gap = r["high"] < lo if bull else r["low"] > hi
                close_through = r["close"] < lo if bull else r["close"] > hi
                new = min(D(1),max(D(0),(hi-x if bull else x-lo)/(hi-lo)))
                state = ("UNOBSERVED_GAP_THROUGH" if full_gap else "INVALIDATED" if close_through
                         else "FULLY_MITIGATED" if new == 1 else "PARTIAL" if new>prior else None)
                if state:
                    revisions.append({"candle":bar(r),"cutoff":cutoff(rows,j),"state":state,
                                      "depth":prior if full_gap else max(prior,new)})
                if close_through or new==1:
                    break
                prior = max(prior,new)
            case["revisions"][mitigation] = revisions
        found[direction].append(case)
    return found


def pivot_indices(rows, period, field):
    op = max if field=="high" else min
    return [
        i for i in range(period,len(rows)-period)
        if all(b["time"]-a["time"]==300 for a,b in pairwise(rows[i-period:i+period+1]))
        and (window:=[r[field] for r in rows[i-period:i+period+1]]).count(op(window))==1
        and rows[i][field]==op(window)
    ]


def exact_smt(primary, peer, period, confirm_count):
    found = []
    right = {r["time"]:r for r in peer}
    for field, sign in (("high",1),("low",-1)):
        peer_pivots = {peer[j]["time"]:j for j in pivot_indices(peer,period,field)}
        common = [j for j in pivot_indices(primary,period,field) if primary[j]["time"] in peer_pivots]
        for a,b in pairwise(common):
            ap,bp = (right[primary[j]["time"]] for j in (a,b))
            x,y = primary[a],primary[b]
            left_move = sign * (y[field]-x[field])/x[field]*10000
            right_move = sign * (bp[field]-ap[field])/ap[field]*10000
            tolerance = D("0.5")
            leader = "primary" if left_move>tolerance and right_move<-tolerance else (
                "peer" if right_move>tolerance and left_move<-tolerance else None
            )
            candidate = b+period
            event = {"period":period,"field":field,"direction":"bearish" if field=="high" else "bullish",
                     "pivots":[bar(r) for r in (x,y,ap,bp)],"moves_bps":[left_move,right_move],
                     "leader":leader,"earliest_candidate":cutoff(primary,candidate),"state":"no divergence"}
            if leader:
                lag_before = ap if leader=="primary" else x
                def crossed(j):
                    r = right.get(primary[j]["time"]) if leader=="primary" else primary[j]
                    return r and sign*(r[field]-lag_before[field])/lag_before[field]*10000>tolerance
                premature = [j for j in range(b+1,candidate+1) if crossed(j)]
                if premature:
                    event |= {"state":"suppressed by laggard","suppressing_opens":[utc(primary[j]["time"]) for j in premature]}
                else:
                    event["state"] = "candidate"
                    event["transitions"] = [{"state":"candidate","cutoff":cutoff(primary,candidate)}]
                    confirmed = confirm_count==0
                    if confirmed:
                        event["transitions"].append({"state":"confirmed","cutoff":cutoff(primary,candidate)})
                    shared = [j for j in range(candidate+1,len(primary)) if primary[j]["time"] in right]
                    for count,j in enumerate(shared,1):
                        if crossed(j):
                            event["transitions"].append({"state":"invalidated","cutoff":cutoff(primary,j)})
                            break
                        if not confirmed and count==confirm_count:
                            event["transitions"].append({"state":"confirmed","cutoff":cutoff(primary,j)})
                            confirmed = True
                    event["state"] = event["transitions"][-1]["state"]
            found.append(event)
    return sorted(found,key=lambda x:x["earliest_candidate"])


def crt(rows):
    found = []
    for hour in range(8,15):
        i = hour*12
        reference = rows[i:i+12]
        high = max(r["high"] for r in reference)
        low = min(r["low"] for r in reference)
        mid = (high+low)/2
        case = {"reference":session(rows,reference[0]["time"],reference[-1]["time"]+300),
                "midpoint":mid,"release":cutoff(rows,i+11),"first_eligible_interaction_open":utc(rows[i+12]["time"]),
                "first_eligible_interaction_close":cutoff(rows,i+12)}
        for j,r in enumerate(rows[i+12:i+24],i+12):
            above,below=r["high"]>high,r["low"]<low
            if not (above or below):
                continue
            inside = low<r["close"]<high
            case["first_boundary_interaction"] = {
                "source":bar(r),"cutoff":cutoff(rows,j),
                "state":"ambiguous" if above and below else "reclaimed" if inside else "candidate",
                "side":"both" if above and below else "high" if above else "low",
                "penetration":r["high"]-high if above else low-r["low"],
                "reclaim":high-r["close"] if above else r["close"]-low,
            }
            break
        found.append(case)
    return found


if __name__ == "__main__":
    market,_ = read_market()
    rows = [r for r in market["EURUSD"] if utc(r["time"]).startswith("2026-11-13")]
    peer = [r for r in market["GBPUSD"] if utc(r["time"]).startswith("2026-11-13")]
    dump("nov13-gbpusd-m5-source.json",[bar(r) for r in peer])
    dump("event-expectations.json",{
        "IND-LEVELS": {
            "previous_day_nov12":session(market["EURUSD"],clock("12T00:00:00"),clock("13T00:00:00")),
            "previous_day_nov17":session(market["EURUSD"],clock("17T00:00:00"),clock("18T00:00:00")),
            "previous_week_nov09_forex_scheduled_open_span":
                session(market["EURUSD"],clock("09T00:00:00")-7200,clock("13T22:00:00")),
            "asia":session(rows,clock("13T00:00:00"),clock("13T09:00:00")),
            "london":session(rows,clock("13T08:00:00"),clock("13T17:00:00")),
            "new_york":session(rows,clock("13T13:00:00"),clock("13T22:00:00")),
        },
        "IND-FVG":gaps(rows),"IND-CRT":crt(rows),
        "IND-SMT-R3-C0":exact_smt(rows,peer,3,0),"IND-SMT-R3-C1":exact_smt(rows,peer,3,1),
        "IND-SMT-R2-C1":exact_smt(rows,peer,2,1),
    })
