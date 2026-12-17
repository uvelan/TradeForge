"""Causal NY-session classification and per-feed, per-pair setup memory."""
from collections import defaultdict
from datetime import timedelta
from statistics import median

from .midnight_market import aggregate, stamp
from .midnight_quality import snapshot


def hour(minutes, end):
    """Twenty fully closed M3 candles, with no imputation across minute gaps."""
    bars=[aggregate(minutes,t,180) for t in range(end-3600,end,180)]
    if any(b is None for b in bars):
        return None
    closes=[bars[0].o]+[b.c for b in bars]
    move=closes[-1]-closes[0]
    travel=sum(abs(b-a) for a,b in zip(closes,closes[1:]))
    return dict(distance=move,efficiency=abs(move)/travel if travel else 0,
                movement=sum(b.h-b.l for b in bars),ticks=sum(b.v for b in bars))


def classify(market, day, decision, minutes, q, cfg):
    current=hour(minutes,decision)
    quote=snapshot(q,decision,cfg)
    history=[]
    d=day
    for _ in range(cfg["slot_weekdays"]):
        d-=timedelta(days=1)
        while d.weekday()>4:
            d-=timedelta(days=1)
        prior=hour(market.load(d)[1],stamp(d)+decision-stamp(day))
        if prior and prior["movement"]>0 and prior["ticks"]>0:
            history.append(prior)
    result=dict(name="unknown",sessions=len(history),direction=None,efficiency=None,
                activity=None,volatility=None,spread=quote["spread"] if quote else None)
    if not current or len(history)<cfg["slot_minimum"]:
        return result
    activity=current["ticks"]/median(h["ticks"] for h in history)
    volatility=current["movement"]/median(h["movement"] for h in history)
    direction="up" if current["distance"]>0 else "down" if current["distance"]<0 else None
    if quote is None or activity<0.50:
        name="low_liquidity"
    elif volatility>=1.50:
        name="volatile"
    elif current["efficiency"]>=0.45:
        name="trending"
    else:
        name="ranging"
    return dict(result,name=name,direction=direction,efficiency=current["efficiency"],
                activity=activity,volatility=volatility)


class Memory:
    """Create a separate instance per registered broker run and symbol."""
    def __init__(self,run,symbol,reference):
        self.run=run
        self.symbol=symbol
        self.reference=reference
        self.rows=defaultdict(list)
        self.last=None

    def observe(self,session):
        day=session["day"]
        if session["run"]!=self.run or session["symbol"]!=self.symbol:
            raise ValueError("Different feed or pair")
        if self.last and day<=self.last:
            raise ValueError("Nonchronological session")
        self.last=day
        if day==self.reference:
            return
        for row in session["cases"]:
            c=row["control"]
            if c["state"] not in ("closed","unfilled","rejected","invalidated"):
                continue
            self.rows[row["environment"]["name"],row["pattern"]].append(
                (day,c["resolved"],c["state"],c["net_r"]))

    def evidence(self,day,name,pattern):
        if self.last and self.last>=str(day):
            raise ValueError("Training overlaps decision session")
        cutoff=stamp(day)
        past=[r for r in self.rows[name,pattern] if r[1]<cutoff]
        closed=[r for r in past if r[2]=="closed"]
        wins=sum(r[3]>0 for r in closed)
        net=sum(r[3] for r in closed)
        dates=len({r[0] for r in closed})
        return dict(observations=len(past),closed=len(closed),days=dates,wins=wins,net_r=net,
                    mean_r=net/len(closed) if closed else None,
                    adverse=dates>=8 and wins*3<len(closed) and net<0)


def apply_regime(control,market,day,minutes,q,cfg,memory):
    if market.symbol!=memory.symbol:
        raise ValueError("Mismatched reference market")
    for c in control:
        if c["symbol"]!=market.symbol or c["day"]!=str(day):
            raise ValueError("Wrong signal population")
        env=classify(market,day,c["decision"],minutes,q,cfg)
        prior=memory.evidence(day,env["name"],c["pattern"])
        c["regime"]=dict(**env,prior=prior,action="risk_block")
        if c["events"][-1]["state"]!="qualified":
            continue
        reason=None
        if env["name"]=="unknown":
            reason="INSUFFICIENT_REGIME_HISTORY"
        elif env["name"]=="low_liquidity":
            reason="LOW_LIQUIDITY"
        elif prior["adverse"]:
            reason="ADVERSE_REGIME_HISTORY"
        if reason:
            c["events"][-1]=dict(at=c["decision"],state="rejected",reason=reason)
            c["gates"]["regime"]=reason
        c["regime"]["action"]=reason or "retain"
    return control
