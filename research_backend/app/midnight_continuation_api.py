"""Read-only, decision-time continuation evidence. No journal or order handlers."""
from datetime import date
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException

from . import db, midnight_calendar, midnight_history
from .config import STORAGE_ROOT
from .midnight_continuation import select
from .midnight_execution import simulate
from .midnight_grade import grade
from .midnight_market import aggregate, session_for, stamp
from .midnight_neighbours import history
from .midnight_quality_history import model_before
from .midnight_routes import Pair, frame, market_for, run_context
from .strategy_midnight import rules_for

router=APIRouter(prefix="/api/midnight-continuation")


def study_root():
    return Path(os.getenv("TRADEFORGE_CONTINUATION_STUDY",
                         str(STORAGE_ROOT/"runtime"/"midnight-continuation-20261217")))


@router.get("/{symbol}/{day}/adaptive")
def continuation(symbol:Pair,day:date,run:str,at:int|None=None,frame_minutes:int=3):
    from scripts.midnight_continuation import read_rows
    from scripts.midnight_learning import FEEDS
    if frame_minutes not in (3,15):
        raise HTTPException(422,"Supported chart frames are 3 and 15 minutes")
    pin,cal=run_context(run)
    if not pin or pin.get("workflow")!="adaptive":
        raise HTTPException(422,"Select the verified adaptive broker archive")
    start,end=stamp(day),stamp(day,5)
    cutoff=at if at is not None else stamp(day,2)
    feed=pin.get("quote_feed",midnight_history.DEMO)
    broker=next(k for k,v in FEEDS.items() if v==feed)
    try:
        rows=read_rows(study_root(),broker,run,symbol,day)
    except (OSError,KeyError,ValueError,TypeError) as exc:
        raise HTTPException(409,"Phase 7 evidence unavailable or changed for this archive") from exc
    q,m,ctrl,cov,part,cfg=frame(symbol,day,"adaptive",cutoff,cal,pin,policy="execution")
    market=market_for(midnight_history.archive_for(pin),symbol,True,pin["quote_manifest_sha256"],pin["m1_sha256"])
    _,_,prev=session_for(market,day,"adaptive")
    rules=rules_for("adaptive")
    with db.transaction() as conn:
        past=history(conn,pin,symbol,day,rules)
        model=model_before(conn,run,symbol,day,rules["reference"])
    cases=select(ctrl,(symbol,day,m,q,prev,cfg,rules,cutoff,cal),past,model,rows)
    currencies=(symbol[:3],symbol[3:])
    for c in cases:
        c["steps"]=grade(c)
        c["calendar_evidence"]=midnight_calendar.evidence(cal,currencies,c.get("calendar_check",c["decision"]))
    simulate(cases,q,m,end,cutoff,rules,cfg,cal)
    for c in cases:
        midnight_calendar.annotate_gates(c,cal,cfg["news_exclusion_minutes"])
    step=frame_minutes*60
    candles=[]
    for t in range(start,min(end,cutoff)-step+1,step):
        b=aggregate(m,t,step)
        if b:
            candles.append(dict(time=b.t,open=b.o/1e5,high=b.h/1e5,low=b.l/1e5,close=b.c/1e5,
                                volume=b.v,available_at=t+step))
    return dict(policy="continuation",start=start,end=end,cutoff=cutoff,candles=candles,cases=cases,
                coverage=cov,partition=part.get("sha256"),feed=feed,run=pin,
                calendar_status=midnight_calendar.evidence(cal,currencies,cutoff),
                calendar=cal.taxonomy,availability="modeled at quote time")
