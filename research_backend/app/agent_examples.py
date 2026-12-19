"""Constructed cohorts for teaching and regression only. No active state."""
from datetime import datetime,timezone

from . import agent_rank, candidate_example, candidate_trials, paper_goals
from .markets.contracts import check,digest


def _prior(row,short):
    sample = row["sample"]
    cut = sample["cut"]
    item = cut["item"]
    clock = cut["assessment"]["at_ms"]
    points = []
    day = 1
    while len(points)<(6 if short else 120):
        stamp = clock-day*86400000
        day += 1
        if datetime.fromtimestamp(stamp//1000,timezone.utc).weekday()>=5:
            continue
        for i in range(3):
            when = stamp+i*1800000
            payoff = (15000,8000,-10000)[i]
            alternatives = {}
            for trial in row["result"]["trials"]:
                # A made-up movement filter avoids every third synthetic loss.
                acted = not ("MOVE" in trial["version"] and i==2)
                alternatives[trial["id"]] = dict(traded=acted,net_bps=payoff if acted else 0)
            step = dict(parent=digest([item["identity"],when]),decision_ms=when,deadline_ms=when+330000,
                recorded_ms=when+331000,session=paper_goals.session_id(item,when),
                alternatives=alternatives,baseline_bps=payoff)
            points.append((digest(step),step))
    return points


def build(case):
    check(case in ("CONCENTRATION","CONFLICT","SPARSE","OCCUPIED","INDIA"),"Select a ranking example")
    market = "INDIA" if case=="INDIA" else "FX"
    rows = []
    for i in range(2):
        sample = candidate_example.sample(market,other=bool(i and case=="CONFLICT"))
        cut = sample["cut"]
        data = cut["assessment"]
        if i and case!="CONFLICT":
            symbol = "GBPUSD" if market=="FX" else "BRAVO"
            identity = digest(["SYNTHETIC",symbol])
            sample.update(symbol=symbol,issuer=symbol,parent=digest([symbol,case]))
            cut["item"].update(symbol=symbol,identity=identity)
            data["primary"].update(symbol=symbol,identity=identity,age_ms=500)
            cut["pin"] = digest([cut["item"],data])
        occupied = [dict(identity=digest(["position"]),issuer="AUDUSD",group="USD")] if case=="OCCUPIED" else []
        sample.update(status="RESERVED",max_slots=2,review_ms=data["at_ms"]-1000,occupied=occupied,
                      lane=dict(max_spread_ticks=10),shadow=dict(deadline_ms=data["at_ms"]+330000,
                      plans={"BUY":{},"SELL":{}}))
        row = candidate_trials.evaluate(sample,None,digest(["SYNTHETIC",case]),"demo",candidate_trials.implementation())
        rows.append((row,_prior(row,case=="SPARSE")))
    report = agent_rank.compute(rows,recorded=candidate_example.CLOSE+4000,code=agent_rank.implementation())
    return dict(report,mode="SYNTHETIC")
