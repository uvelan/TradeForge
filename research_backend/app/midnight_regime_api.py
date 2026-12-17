"""Read-only historical regime replay and outcome analysis. No order endpoints."""
from collections import defaultdict
from datetime import date
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException

from . import midnight_history, midnight_calendar
from .config import STORAGE_ROOT
from .midnight_execution import simulate
from .midnight_grade import grade
from .midnight_market import aggregate, stamp
from .midnight_regime import apply_regime
from .midnight_routes import Pair, frame, market_for, run_context
from .strategy_midnight import rules_for

router=APIRouter(prefix="/api/midnight-regime")
Broker=Literal["brokers-mt5","exness","dukascopy"]


def study_root():
    return Path(os.getenv("TRADEFORGE_REGIME_STUDY",str(STORAGE_ROOT/"runtime"/"midnight-regime-20261217")))


def study(broker):
    from scripts.midnight_regime import read_study
    try:
        return read_study(study_root(),broker)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise HTTPException(409,"Regime study missing or changed for this broker") from exc


def stats(rows,policy):
    trades=[c[policy] for c in rows]
    pnl=[t["net_r"] for t in trades if t["state"]=="closed"]
    peak=dd=value=0
    for r in pnl:
        value+=r
        peak=max(value,peak)
        dd=max(dd,peak-value)
    wins=sum(x>0 for x in pnl)
    return dict(observations=len(rows),orders=sum(t["placed"] for t in trades),
                stale=sum(t["reason"]=="STALE_QUOTE" for t in trades),
                closed=len(pnl),wins=wins,losses=sum(x<0 for x in pnl),
                win_pct=100*wins/len(pnl) if pnl else None,net_r=value if pnl else None,
                mean_r=value/len(pnl) if pnl else None,max_drawdown_r=dd if pnl else None)


def summary(sessions,symbol,scope):
    selected=[s for s in sessions if s["symbol"]==symbol]
    cases=[]
    groups=defaultdict(list)
    regimes=defaultdict(list)
    links={}
    priority={}
    dates=defaultdict(set)
    for s in selected:
        for c in s["cases"]:
            name=c["environment"]["name"]
            key=name,c["pattern"]
            groups[key].append(c)
            regimes[name].append(c)
            cases.append(c)
            closed=c["control"]["state"]=="closed"
            if closed:
                dates[key].add(s["day"])
            rank=2 if closed else int(c["control"]["placed"])
            if scope=="historical" and rank>=priority.get(key,-1):
                priority[key]=rank
                links[key]=(f"/?midnight={symbol}/{s['day']}/adaptive&policy=regime&case={c['case']}"
                            f"&at={c['decision']}&run={s['run']}")
    return dict(sessions=len(selected),complete=sum(s["complete"] for s in selected),
                last=selected[-1]["day"] if selected else None,
                control=stats(cases,"control"),regime=stats(cases,"regime"),
                environments=[dict(name=k,control=stats(v,"control"),regime=stats(v,"regime"))
                              for k,v in sorted(regimes.items())],
                patterns=[dict(name=k[0],pattern=k[1],days=len(dates[k]),replay=links.get(k),**stats(v,"control"))
                          for k,v in sorted(groups.items(),key=lambda x:(-len(dates[x[0]]),x[0]))])


@router.get("/performance")
def performance(broker:Broker,symbol:Pair,scope:Literal["historical","prospective"]="historical"):
    historical,future,upcoming,_=study(broker)
    return dict(next_session=str(upcoming),broker=broker,symbol=symbol,scope=scope,
                **summary(historical if scope=="historical" else future,symbol,scope))


@router.get("/{symbol}/{day}/adaptive")
def regime_replay(symbol:Pair,day:date,run:str,at:int|None=None,frame_minutes:int=3):
    from scripts.midnight_regime import rebuild
    from scripts.midnight_learning import FEEDS
    if frame_minutes not in (3,15):
        raise HTTPException(422,"Supported chart frames are 3 and 15 minutes")
    pin,cal=run_context(run)
    if not pin or pin.get("workflow")!="adaptive":
        raise HTTPException(422,"Select a verified adaptive archive")
    feed=pin.get("quote_feed",midnight_history.DEMO)
    broker=next(k for k,v in FEEDS.items() if v==feed)
    historical,_,_,_=study(broker)
    if not historical or historical[0]["run"]!=run:
        raise HTTPException(409,"Wrong training archive")
    start,end=stamp(day),stamp(day,5)
    cutoff=at if at is not None else stamp(day,2)
    q,m,cases,cov,part,cfg=frame(symbol,day,"adaptive",cutoff,cal,pin,policy="execution")
    market=market_for(midnight_history.archive_for(pin),symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
    memory=rebuild(historical,run,symbol,day)
    apply_regime(cases,market,day,m,q,cfg,memory)
    currencies=(symbol[:3],symbol[3:])
    for c in cases:
        c["steps"]=grade(c)
        c["calendar_evidence"]=midnight_calendar.evidence(cal,currencies,c.get("calendar_check",c["decision"]))
    simulate(cases,q,m,end,cutoff,rules_for("adaptive"),cfg,cal)
    for c in cases:
        midnight_calendar.annotate_gates(c,cal,cfg["news_exclusion_minutes"])
    step=frame_minutes*60
    candles=[]
    for t in range(start,min(end,cutoff)-step+1,step):
        b=aggregate(m,t,step)
        if b:
            candles.append(dict(time=b.t,open=b.o/1e5,high=b.h/1e5,low=b.l/1e5,close=b.c/1e5,
                                volume=b.v,available_at=t+step))
    return dict(policy="regime",start=start,end=end,cutoff=cutoff,candles=candles,cases=cases,
                coverage=cov,partition=part.get("sha256"),feed=feed,run=pin,
                calendar_status=midnight_calendar.evidence(cal,currencies,cutoff),
                calendar=cal.taxonomy,availability="modeled at quote time")
