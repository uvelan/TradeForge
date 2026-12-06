"""Market Terminal read-only replay and explicit, idempotent operator decisions."""
from datetime import date
from functools import lru_cache
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import midnight_calendar
from .config import STORAGE_ROOT
from .midnight_calendar import BUNDLED, evidence as calendar_evidence, registered_runs, resolve_run
from .db import transaction, utc_now
from .domain import journal_materialize
from .midnight_detector import detect
from .midnight_execution import activation_priority, simulate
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
    return Market(root,json.loads(midnight_calendar.QUOTE_MANIFEST.read_text()),symbol)


class Action(BaseModel, extra="forbid"):
    case: str = Field(pattern="^[a-f0-9]{20}$")
    at: int
    kind: Literal["pass","paper"]
    levels: tuple[int,int,int] | None = None
    equity: int = Field(default=10000,gt=0,le=100000000)
    risk_pct: float = Field(default=0.5,gt=0,le=2)


@router.get('/runs')
def available_runs():
    directory=os.getenv('TRADEFORGE_MIDNIGHT_CALENDARS',str(BUNDLED))
    return [dict(id=pin['id'],label=(f'{calendar.taxonomy} · {calendar.digest[:8]}' if calendar else 'v2 control · no calendar'),**{'calendar_sha256':pin['calendar_sha256']})
            for pin,calendar in registered_runs(directory)]


def run_context(run):
    try:
        return resolve_run(run,os.getenv('TRADEFORGE_MIDNIGHT_CALENDARS',str(BUNDLED)))
    except (ValueError, KeyError, OSError) as error:
        raise HTTPException(409,'Pinned calendar run unavailable or invalid') from error


def frame(symbol,day,variant,at,calendar=None):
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
    cases,coverage=detect(symbol,day,minutes,q,prior,cfg,RULES,variant,at,calendar)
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


def replay_operator_choices(cases, stored, partition, q, minutes, end, at, cfg, calendar):
    """One timeline per session/run. Saved instructions remain immutable on reads."""
    orders = []
    by_id = {case["id"]: case for case in cases}
    incomplete = None
    for case in cases:
        rec = stored.get(case["id"])
        if not rec or rec["at"] > at:
            continue
        case["operator"] = rec
        case["operator_events"] = []
        if rec["kind"] == "pass":
            continue
        plan = rec.get("plan") or {}
        if (case.get("decision") != rec["at"] or not partition or rec.get("partition") != partition
                or not isinstance(plan.get("planned_R"), (int, float))
                or not all(type(plan.get(key)) is int and plan[key] > 0
                           for key in ("entry", "stop", "target", "risk"))):
            case["operator_error"] = "Saved plan or pinned decision evidence unavailable"
            priority = (rec["at"], case["branch"] != "short", case["id"])
            incomplete = min(priority, incomplete) if incomplete else priority
            continue
        orders.append({**case, "plan": plan, "events": [{"at": rec["at"], "state": "qualified"}]})
    # An incomplete historical instruction leaves its subsequent occupancy unknown.
    executable = []
    for order in orders:
        if incomplete and activation_priority(order) > incomplete:
            by_id[order["id"]]["operator_error"] = "Earlier operator instruction has unavailable evidence"
        else:
            executable.append(order)
    simulate(executable, q, minutes, end, at, RULES, cfg, calendar)
    for order in executable:
        by_id[order["id"]]["operator_events"] = order["events"][1:]


@router.get("/{symbol}/{day}/{variant}")
def replay(symbol:Pair,day:date,variant:Variant,at:int|None=None,frame_minutes:int=3,run:str|None=None):
    at=stamp(day,2) if at is None else at
    pin,calendar=run_context(run)
    q,minutes,cases,coverage,part,cfg=frame(symbol,day,variant,at,calendar)
    session=f'{symbol}/{day}/{variant}' + (f'@{run}' if run else '')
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
        stored={r[0].split(':')[-1]:json.loads(r[1]) for r in db.execute(
            "SELECT case_id,payload FROM midnight_operator_decisions WHERE session=?", (session,))}
    for c in cases:
        c['steps']=grade(c)
        if variant=='strict':
            decision=c.get('decision',c['arm']-180)
            c['calendar_evidence']=calendar_evidence(calendar,(symbol[:3],symbol[3:]),decision)
    replay_operator_choices(cases,stored,part.get("sha256"),q,minutes,end,at,cfg,calendar)
    simulate(cases,q,minutes,end,at,RULES,cfg,calendar)
    if pin and variant == 'strict':
        for c in cases:
            midnight_calendar.annotate_gates(c,calendar,cfg['news_exclusion_minutes'])
    return dict(start=start,end=end,cutoff=at,candles=candles,cases=cases,coverage=coverage,
                partition=part.get("sha256"),feed=RULES["feed"],run=pin,calendar_status=calendar_evidence(calendar,(symbol[:3],symbol[3:]),at),
                calendar='unavailable' if calendar is None else calendar.taxonomy,availability="modeled at quote time")


@router.post("/{symbol}/{day}/{variant}")
def decide(symbol:Pair,day:date,variant:Variant,body:Action,run:str|None=None):
    pin,calendar=run_context(run)
    _,_,cases,_,part,cfg=frame(symbol,day,variant,body.at,calendar)
    c=next((c for c in cases if c["id"]==body.case),None)
    if not c:
        raise HTTPException(409,"Case was unavailable at this cutoff")
    plan=freeze(c,body,cfg)
    key=f"{symbol}/{day}/{variant}"
    link=f"/?midnight={key}&case={c['id']}&at={body.at}"
    db_id=(f'{run}:' if run else '')+c['id']
    if run:
        key+=f'@{run}'
        link+=f'&run={run}'
    payload=dict(kind=body.kind,at=body.at,plan=plan,partition=part["sha256"],replay=link)
    if pin:
        payload['run']=pin
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        old=db.execute("SELECT payload FROM midnight_operator_decisions WHERE case_id=?",(db_id,)).fetchone()
        if old:
            existing=json.loads(old[0])
            if any(existing.get(k)!=v for k,v in payload.items()):
                raise HTTPException(409,"This case already has a frozen operator decision")
            return existing
        seq=db.execute("SELECT coalesce(max(sequence),0)+1 FROM journal_entries WHERE kind='CHART'").fetchone()[0]
        uid=f"CHART-{seq:05d}"
        payload["journal_id"]=uid
        db.execute("INSERT INTO journal_entries VALUES(?,?,?,?,?,?)",(uid,"CHART",seq,
                   f"Midnight FVG · {symbol} · {body.kind}",link,utc_now()))
        db.execute("INSERT INTO midnight_operator_decisions VALUES(?,?,?)",(db_id,key,json.dumps(payload)))
    journal_materialize()
    return payload
