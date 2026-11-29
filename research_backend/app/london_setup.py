"""London CISD v1 on a checksum-bound EURUSD / GBPUSD M1 replay."""
from datetime import UTC, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from .indicator_coverage import aggregate_ohlc
from .indicators import Bar, swing_points
from .smt import detect_smt

LONDON = ZoneInfo("Europe/London")
VERSION = "LONDON_CISD_V1"


def session_window(cutoff):
    day = datetime.fromtimestamp(cutoff, UTC).astimezone(LONDON).date()
    return tuple(int(datetime.combine(day, time(10, minute), LONDON).timestamp()) for minute in (0, 15))


def decision_opens(start, end, cutoff):
    """M1 opens whose scheduled close is within the half-open decision window."""
    return range(start - 60, min(end - 60, cutoff), 60)


def available(row):
    return max(row["time"] + 60, row.get("available_at") or 0)


def points(row, field):
    value = Decimal(str(row[field])) * 100000
    if value != value.to_integral_value():
        raise ValueError("EURUSD quote cannot be represented in recorded five-decimal points")
    return int(value)


def closed_quarters(rows):
    """Only complete UTC buckets; the last child need not be the last arrival."""
    buckets = {}
    for t, row in rows.items():
        buckets.setdefault(t - t % 900, []).append(row)
    quarters = {}
    for t, children in buckets.items():
        children.sort(key=lambda r: r["time"])
        if [r["time"] for r in children] == list(range(t, t+900, 60)):
            quarters[t] = (Bar(time=t, **aggregate_ohlc([Bar(**r) for r in children])), max(map(available,children)))
    return quarters


def context(left, right, at, direction, period, tolerance, confirmation):
    end = at - at % 900
    t = end - 900
    times = []
    while t in left and t in right and max(left[t][1],right[t][1]) <= at:
        times.append(t)
        t -= 900
    times.reverse()
    if len(times) < 2*period+2:
        return None, "UNAVAILABLE", "Insufficient contiguous paired M15 history"
    events = detect_smt([left[t][0] for t in times],[right[t][0] for t in times],period,900,
                        alignment_bars=0,tolerance_bps=tolerance,confirmation_bars=confirmation)
    matches = [e for e in events if e["direction"] == direction and e["status"] == "SMT_CONFIRMED"]
    if not matches:
        return None, "FAILED", "No confirmed direction-matching exact-open M15 divergence"
    event=max(matches,key=lambda e:(e["confirmed_at"],e["id"]))
    first = min(event[lane]["previous"]["time"] for lane in ("primary","comparison")) - period*900
    support = [t for t in times if first <= t < event["confirmed_at"]]
    event = {**event,"available_at":max(max(left[t][1],right[t][1]) for t in support),
             "support_m15_opens":support}
    return event, "MATCHED", "Confirmed paired M15 pivots at the trigger cutoff"


def sweep(rows, run, trigger, direction, period):
    first = run[0]["time"]
    # The candle ending at first cannot confirm a swing strictly before first.
    t = first-120
    prior = []
    while t in rows and available(rows[t]) <= first:
        if available(rows[t]) < first:
            prior.append(Bar(**rows[t]))
        elif prior:
            break
        t -= 60
    prior.reverse()
    sign = 1 if direction == "bullish" else -1
    key = "Swing low" if sign == 1 else "Swing high"
    swings = swing_points(prior,period)[key]
    for i in reversed(range(len(swings))):
        if swings[i] is None:
            continue
        level = points({"price":swings[i]},"price")
        support = prior[i-2*period:i+1]
        proof = {"pivot":prior[i-period].time,"confirmed":max(available(rows[b.time]) for b in support),
                 "level_points":level}
        for row in [*run,trigger]:
            extreme=points(row,"low" if sign==1 else "high")
            if sign*(extreme-level)<0 and sign*(points(row,"close")-level)>0:
                return "MATCHED",dict(proof,reclaim=row["time"])
        return "FAILED",proof
    return "UNAVAILABLE",None


def evaluate(market, peer, cutoff, rules, require_sweep=False):
    start,end = session_window(cutoff)
    rows = {r["time"]:r for r in market["candles"] if available(r)<=cutoff}
    peers = {r["time"]:r for r in peer.get("candles",[]) if available(r)<=cutoff}
    left,right = closed_quarters(rows),closed_quarters(peers)
    period,tolerance,confirmation = rules["period"],rules["tolerance_bps"],rules["confirmation_bars"]
    report = {"version":VERSION,"cutoff":cutoff,"window":[start,end],"require_sweep":require_sweep,
              "unit":"0.00001 USD per EUR","risk_reward":"1:2 planned","candidates":[],
              "primary_pins":market["partitions"],"peer_pins":peer.get("partitions",[]),
              "execution":"UNAVAILABLE: no executable quote was evaluated"}
    candidates = report["candidates"]
    # Check candidate closes at the inclusive start and strictly before the deadline.
    nominal_opens = decision_opens(start, end, cutoff)
    # An earlier open can have its first usable close inside the window.
    delayed_opens = (t for t,row in rows.items() if t < start-60 and start <= available(row) < end)
    for t in sorted(set(nominal_opens).union(delayed_opens)):
        if t+60>cutoff:
            break
        trigger=rows.get(t)
        if not trigger:
            candidates.append({"trigger":t,"state":"UNAVAILABLE","reason":"Missing expected EURUSD M1 candle"})
            continue
        at=available(trigger)
        if not start<=at<end:
            continue
        change=points(trigger,"close")-points(trigger,"open")
        if not change:
            continue
        sign=1 if change>0 else -1
        direction="bullish" if sign==1 else "bearish"
        run=[]
        previous=t-60
        while previous in rows and available(rows[previous])<=at:
            bar=rows[previous]
            if sign*(points(bar,"close")-points(bar,"open"))>=0:
                break
            run.append(bar)
            previous-=60
        candidate={"trigger":t,"direction":direction,"confirmed_at":at,"state":"FAILED"}
        if previous not in rows or available(rows[previous])>at:
            candidates.append(dict(candidate,state="UNAVAILABLE",reason="Reference run boundary unavailable"))
            continue
        if not run:
            continue
        run.reverse()
        level=points(run[0],"open")
        candidate.update(reference=run[0]["time"],reference_points=level,a=run[-1]["time"])
        candidates.append(candidate)
        if sign*(points(trigger,"close")-level)<=0:
            candidate["reason"]="Trigger did not close strictly through the first reference open"
            continue
        event,state,reason=context(left,right,at,direction,period,tolerance,confirmation)
        candidate.update(smt=event,state=state,reason=reason)
        if not event:
            continue
        if require_sweep:
            state,proof=sweep(rows,run,trigger,direction,period)
            candidate.update(sweep=proof,state=state)
            if state!="MATCHED":
                candidate["reason"]="Prior confirmed M1 swing and strict same-candle reclaim required"
                continue
        c=rows.get(t+60)
        if not c:
            candidate.update(state="PENDING" if cutoff<t+120 else "UNAVAILABLE",reason="Awaiting FVG third candle")
            continue
        near,far=(("low","high") if sign==1 else ("high","low"))
        edge=points(run[-1],far)
        inner=points(c,near)
        if sign*(inner-edge)<=0:
            candidate.update(state="FAILED",reason="No positive-width three-candle FVG")
            continue
        candidate.update(zone_points=sorted([inner,edge]),zone_at=max(at,available(c)),state="PENDING",reason="Awaiting first wick touch")
        frontier=candidate["zone_at"]
        for rt in range(t+120,min(end-60,cutoff),60):
            if rt+60>cutoff:
                break
            row=rows.get(rt)
            if not row:
                candidate.update(state="UNAVAILABLE",reason="Retest sequence incomplete",missing_open=rt)
                break
            frontier=max(frontier,available(row))
            if frontier>=end:
                break
            if sign*(points(row,"close")-edge)<0:
                candidate.update(state="FAILED",reason="Retest closed beyond the far edge",decision_at=frontier,decision_open=rt)
                break
            if points(row,"low")<=max(edge,inner) and points(row,"high")>=min(edge,inner):
                candidate.update(state="MATCHED",reason="First FVG wick touch; plan eligible",decision_at=frontier,decision_open=rt)
                break
        if candidate["state"]=="PENDING" and cutoff>=end:
            candidate.update(state="FAILED",reason="London window expired")
    # Keep the witness candle separate from the inspection clock, including failed
    # candidates inspected much later. A missing candle cannot itself be bookmarked.
    for candidate in candidates:
        t=candidate["trigger"]
        if "decision_at" in candidate:
            continue
        if candidate["reason"]=="London window expired":
            candidate["decision_open"]=max((ts for ts,row in rows.items() if ts<end and available(row)<=end),default=None)
            candidate["decision_at"]=end
        elif t in rows:
            witness=t+60 if candidate["reason"]=="No positive-width three-candle FVG" else t
            candidate["decision_open"]=witness
            candidate["decision_at"]=max(available(rows[witness]),available(rows[t])) if candidate["state"]=="FAILED" else cutoff
        else:
            candidate["decision_open"]=None
    return report
