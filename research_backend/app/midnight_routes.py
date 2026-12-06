"""Market Terminal read-only replay and explicit, idempotent operator decisions."""
from datetime import date
from functools import lru_cache
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .config import STORAGE_ROOT
from .db import transaction, utc_now
from .domain import journal_materialize
from .midnight_detector import detect
from .midnight_execution import simulate
from .midnight_grade import grade
from .midnight_market import Market, aggregate, stamp
from .midnight_policy import position_size

router=APIRouter(prefix="/api/midnight")
ROOT=Path(__file__).resolve().parents[2]
RULES=json.loads((Path(__file__).with_name("midnight_rules.json")).read_text())
Pair=Literal["AUDUSD","GBPUSD"]
Variant=Literal["strict","baseline"]


@lru_cache(maxsize=4)
def market_for(root,symbol):
    return Market(root,json.loads((ROOT/"docs/midnight-fvg/manifest.json").read_text()),symbol)


class Action(BaseModel, extra="forbid"):
    case: str = Field(pattern="^[a-f0-9]{20}$")
    at: int
    kind: Literal["pass","paper"]
    levels: tuple[int,int,int] | None = None
    equity: int = Field(default=10000,gt=0,le=100000000)
    risk_pct: float = Field(default=0.5,gt=0,le=2)


def frame(symbol,day,variant,at):
    if not RULES["start"]<=str(day)<RULES["end_exclusive"] or day.weekday()>4:
        raise HTTPException(422,"Choose a scheduled research date")
    start,end=stamp(day),stamp(day,5)
    if not start<=at<=end+60:
        raise HTTPException(422,"Choose a cutoff within the research session")
    root=Path(os.getenv("TRADEFORGE_MIDNIGHT_QUOTES",str(STORAGE_ROOT/"midnight-fvg-quotes-v1")))
    market=market_for(root,symbol)
    try:
        q,minutes,prior=market.session(day)
    except (OSError,ValueError) as error:
        raise HTTPException(409,"Pinned quote file missing or changed. Restore the manifest-matched archive.") from error
    cfg=RULES["variants"][variant]
    cases,coverage=detect(symbol,day,minutes,q,prior,cfg,RULES,variant,at)
    return q,minutes,cases,coverage,market.parts[str(day)],cfg


def freeze(case,body,cfg):
    if body.kind=="pass":
        return {}
    if case.get("decision")!=body.at or case["events"][-1]["state"]!="qualified":
        raise HTTPException(409,"A paper limit requires the exact qualified decision cutoff")
    p=dict(case["plan"])
    if body.levels is not None:
        entry,stop,target=body.levels
        correct=stop<entry<target if case["branch"]=="long" else target<entry<stop
        if not correct or min(body.levels)<=0:
            raise HTTPException(422,"Invalid directional levels or zero risk")
        risk=abs(entry-stop)
        p=dict(entry=entry,stop=stop,target=target,risk=risk,planned_R=abs(target-entry)/risk)
    sizing=position_size(p["risk"],dict(equity_usd=body.equity,risk_fraction=body.risk_pct/100,unit_increment=1000))
    if sizing["units"]<1000:
        raise HTTPException(422,"Risk budget cannot fund the minimum size")
    return p | dict(size=sizing,level_source="operator" if body.levels else "mechanical")


@router.get("/{symbol}/{day}/{variant}")
def replay(symbol:Pair,day:date,variant:Variant,at:int|None=None,frame_minutes:int=3):
    at=stamp(day,2) if at is None else at
    q,minutes,cases,coverage,part,cfg=frame(symbol,day,variant,at)
    start,end=stamp(day),stamp(day,5)
    if frame_minutes not in (3,15):
        raise HTTPException(422,'Supported chart frames are 3 and 15 minutes')
    step=frame_minutes*60
    candles=[]
    for t in range(start,min(end,at)-step+1,step):
        b=aggregate(minutes,t,step)
        if b:
            candles.append(dict(time=b.t,open=b.o/1e5,high=b.h/1e5,low=b.l/1e5,close=b.c/1e5,volume=b.v,available_at=t+step))
    with transaction() as db:
        stored={r[0]:json.loads(r[1]) for r in db.execute(
            "SELECT case_id,payload FROM midnight_operator_decisions WHERE session=?", (f"{symbol}/{day}/{variant}",))}
    for c in cases:
        c['steps']=grade(c)
        rec=stored.get(c["id"])
        if rec and rec["at"]<=at:
            c["operator"]=rec
            if rec["kind"]=="paper":
                order={**c,"plan":rec["plan"],"events":[{"at":c["decision"],"state":"qualified"}]}
                simulate([order],q,minutes,end,at,RULES,cfg)
                c["operator_events"]=order["events"][1:]
    simulate(cases,q,minutes,end,at,RULES,cfg)
    return dict(start=start,end=end,cutoff=at,candles=candles,cases=cases,coverage=coverage,
                partition=part.get("sha256"),feed=RULES["feed"],calendar="unavailable",availability="modeled at quote time")


@router.post("/{symbol}/{day}/{variant}")
def decide(symbol:Pair,day:date,variant:Variant,body:Action):
    _,_,cases,_,part,cfg=frame(symbol,day,variant,body.at)
    c=next((c for c in cases if c["id"]==body.case),None)
    if not c:
        raise HTTPException(409,"Case was unavailable at this cutoff")
    plan=freeze(c,body,cfg)
    key=f"{symbol}/{day}/{variant}"
    link=f"/?midnight={key}&case={c['id']}&at={body.at}"
    payload=dict(kind=body.kind,at=body.at,plan=plan,partition=part["sha256"],replay=link)
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        old=db.execute("SELECT payload FROM midnight_operator_decisions WHERE case_id=?",(c["id"],)).fetchone()
        if old:
            existing=json.loads(old[0])
            if any(existing[k]!=v for k,v in payload.items()):
                raise HTTPException(409,"This case already has a frozen operator decision")
            return existing
        seq=db.execute("SELECT coalesce(max(sequence),0)+1 FROM journal_entries WHERE kind='CHART'").fetchone()[0]
        uid=f"CHART-{seq:05d}"
        payload["journal_id"]=uid
        db.execute("INSERT INTO journal_entries VALUES(?,?,?,?,?,?)",(uid,"CHART",seq,
                   f"Midnight FVG · {symbol} · {body.kind}",link,utc_now()))
        db.execute("INSERT INTO midnight_operator_decisions VALUES(?,?,?)",(c["id"],key,json.dumps(payload)))
    journal_materialize()
    return payload
