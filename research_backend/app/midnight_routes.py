"""Market Terminal read-only replay and explicit, idempotent operator decisions."""
from datetime import date
from functools import lru_cache
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import midnight_calendar, midnight_history
from .config import STORAGE_ROOT
from .midnight_calendar import BUNDLED, evidence as calendar_evidence, registered_runs, resolve_run
from .db import transaction, utc_now
from .domain import journal_materialize
from .midnight_detector import detect
from .midnight_execution import activation_priority, simulate
from .midnight_grade import grade
from .midnight_learning import learning, prior_summary
from .midnight_market import Market, aggregate, session_for, stamp
from .midnight_policy import position_size
from .midnight_versions import rules_digest
from .strategy_midnight import legacy_external, rules_for

router=APIRouter(prefix="/api/midnight")
router.add_api_route("/learning", learning, methods=["GET"])
ROOT=Path(__file__).resolve().parents[2]
RULES=json.loads((Path(__file__).with_name("midnight_rules.json")).read_text())
Pair=Literal["AUDUSD","GBPUSD"]
Variant=Literal["strict","baseline","sequential","external","context","normalized","reference","adaptive"]


@lru_cache(maxsize=4)
def market_for(root,symbol,rollover=False,expanded_sha=None,m1_sha=None):
    path = Path(root)/"manifest.json" if expanded_sha else midnight_calendar.QUOTE_MANIFEST
    raw = path.read_bytes()
    if expanded_sha and midnight_calendar.sha(raw) != expanded_sha:
        raise ValueError("Extended archive changed")
    manifest = json.loads(raw)
    verified = None
    if m1_sha:
        from .midnight_normalized import read_evidence
        evidence = (Path(root) / "verified-m1.json").read_bytes()
        if midnight_calendar.sha(evidence) != m1_sha:
            raise ValueError("M1 evidence changed")
        verified = read_evidence(evidence, manifest["feed"], expanded_sha)
    return Market(root,manifest,symbol,rollover=rollover,verified_minutes=verified)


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
    runs = []
    for rollover, variant in ((True, "strict"), (False, "strict"), (True, "sequential"), (True, "external"), (True, "context")):
        for pin, calendar in registered_runs(directory, rollover=rollover, variant=variant):
            label = f"{calendar.taxonomy} · {calendar.digest[:8]}" if calendar else "No calendar"
            policy = "NY rollover" if rollover else "Original"
            runs.append(dict(id=pin["id"], variant=variant, sequential=variant == "sequential", label=f"{policy} · {label}", calendar_sha256=pin["calendar_sha256"]))
    for pin, calendar in midnight_history.local_runs():
        window = pin["window"]
        source = "exports + weekly pages" if any(name.endswith("-html") for name in calendar.sources) else "exports"
        broker = {midnight_history.EXNESS: "Exness Standard",
                  midnight_history.DUKASCOPY: "Dukascopy"}.get(pin.get("quote_feed"), "MT5")
        label = f'{broker} {window["start"]} to {window["end"]} · {source} · {calendar.digest[:8]}'
        runs.append(dict(id=pin["id"], variant=pin["workflow"], label=label, window=window,
                         quote_manifest_sha256=pin["quote_manifest_sha256"],
                         calendar_sha256=pin["calendar_sha256"]))
    return runs


def run_context(run):
    if run:
        for pin, calendar in midnight_history.local_runs():
            if pin["id"] == run:
                return pin, calendar
    try:
        return resolve_run(run,os.getenv('TRADEFORGE_MIDNIGHT_CALENDARS',str(BUNDLED)))
    except (ValueError, KeyError, OSError) as error:
        raise HTTPException(409,'Pinned calendar run unavailable or invalid') from error


def frame(symbol,day,variant,at,calendar=None,pin=None,*,policy="baseline"):
    if policy!="baseline" and variant!="adaptive":
        raise HTTPException(422,"Learning requires adaptive research inputs")
    window = (pin or {}).get("window")
    if variant in ("normalized", "reference", "adaptive") and not (window and pin.get("m1_sha256")):
        raise HTTPException(422, "Choose a verified broker comparison with M1 evidence")
    if window and variant != pin["workflow"]:
        raise HTTPException(409, "The comparison belongs to another workflow")
    scheduled = (window["start"] <= str(day) <= window["end"] if window
                 else RULES["start"] <= str(day) < RULES["end_exclusive"])
    if not scheduled or day.weekday()>4:
        raise HTTPException(422,"Choose a scheduled research date")
    start,end=stamp(day),stamp(day,5)
    if not start<=at<=end+60:
        raise HTTPException(422,"Choose a cutoff within the research session")
    root=Path(os.getenv("TRADEFORGE_MIDNIGHT_QUOTES",str(STORAGE_ROOT/"midnight-fvg-quotes-v1")))
    try:
        market = (market_for(midnight_history.archive_for(pin), symbol, True, pin["quote_manifest_sha256"], pin.get("m1_sha256"))
                  if window else market_for(root, symbol, bool(pin and pin["version"] == 3)))
        q,minutes,prior=session_for(market,day,variant)
    except (OSError,ValueError) as error:
        raise HTTPException(409,"Pinned quote file missing or changed. Restore the manifest-matched archive.") from error
    rules = rules_for(variant, pin)
    if pin and pin["rules_sha256"] != rules_digest(midnight_calendar.RULES_PATH, variant, legacy=legacy_external(pin)):
        raise HTTPException(409, "Select inputs for this Midnight workflow")
    if variant in ("sequential", "external", "context", "normalized") and not pin:
        raise HTTPException(422, "Select matching versioned research inputs")
    cfg=rules["variants"][variant]
    cases,coverage=detect(symbol,day,minutes,q,prior,cfg,rules,variant,at,calendar)
    if policy!="baseline":
        from .midnight_neighbours import additional, apply_policy, history
        with transaction() as conn:
            rec = conn.execute("SELECT receipt FROM midnight_learning_runs WHERE run_id=? AND workflow='adaptive'",
                               (pin["id"],)).fetchone()
            if not rec or json.loads(rec[0])["pin"]!=pin:
                raise HTTPException(409,"Import the verified adaptive study for this broker first")
            past = history(conn,pin,symbol,day,rules)
        extra = (additional(symbol,day,minutes,q,prior,cfg,rules,at,calendar,cases)
                 if policy in ("learned","execution","forward","spread") else [])
        cases = apply_policy(cases,extra,past,day)
        if policy in ("execution","forward","spread"):
            from .midnight_quality_history import model_before
            with transaction() as conn:
                if not conn.execute("SELECT 1 FROM midnight_quality_runs WHERE run_id=?", (pin["id"],)).fetchone():
                    raise HTTPException(409,"Import the verified execution study for this broker first")
                model = model_before(conn,pin["id"],symbol,day,rules["reference"])
            model.apply(cases,q,cfg)
            if policy=="spread":
                from .midnight_cohort import compare_spread
                cases=compare_spread(cases,(symbol,day,minutes,q,prior,cfg,rules,at,calendar),past,model)
            if policy=="forward":
                from .midnight_forward import challenge
                cases=challenge(cases,(symbol,day,minutes,q,prior,cfg,rules,at,calendar),past,model)
    return q,minutes,cases,coverage,market.parts[str(day)],cfg


def freeze(case,body,cfg):
    if case.get("learning"):
        raise HTTPException(422,"Learning comparisons are read-only")
    if body.kind=="pass":
        return {}
    if case.get("decision")!=body.at or case["events"][-1]["state"]!="qualified":
        raise HTTPException(409,"A paper limit requires the exact qualified decision cutoff")
    if case.get("variant") in ("reference", "adaptive") and (body.levels is not None or body.risk_pct > cfg["risk_fraction"]*100):
        raise HTTPException(422, "Use the mechanical plan and its risk cap")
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
def replay(symbol:Pair,day:date,variant:Variant,at:int|None=None,frame_minutes:int=3,run:str|None=None,
           policy:Literal["baseline","filtered","learned","execution","forward","spread"]="baseline"):
    at=stamp(day,2) if at is None else at
    pin,calendar=run_context(run)
    q,minutes,cases,coverage,part,cfg=frame(symbol,day,variant,at,calendar,pin,policy=policy)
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
        if variant!='baseline':
            decision=c.get('decision',c.get('sweep_close_checked',c['arm']-180))
            if variant in ("sequential", "external", "context", "normalized"):
                decision = next((e["at"] for e in c["events"] if e["at"] > c["arm"]
                                 and e.get("reason") in ("NEWS_BLACKOUT", "UNKNOWN_CALENDAR")), decision)
            c['calendar_evidence']=calendar_evidence(calendar,(symbol[:3],symbol[3:]),c.get("calendar_check",decision))
    if policy=="baseline":
        replay_operator_choices(cases,stored,part.get("sha256"),q,minutes,end,at,cfg,calendar)
    simulate(cases,q,minutes,end,at,RULES,cfg,calendar)
    if pin and variant != 'baseline':
        for c in cases:
            midnight_calendar.annotate_gates(c,calendar,cfg['news_exclusion_minutes'])
    if policy=="baseline" and variant == "adaptive" and cases:
        with transaction() as db:
            for c in cases:
                c["prior_evidence"] = prior_summary(db, pin["id"], day, c)
    return dict(policy=policy,start=start,end=end,cutoff=at,candles=candles,cases=cases,coverage=coverage,
                partition=part.get("sha256"),feed=(pin or {}).get("quote_feed", RULES["feed"]),run=pin,calendar_status=calendar_evidence(calendar,(symbol[:3],symbol[3:]),at),
                calendar='unavailable' if calendar is None else calendar.taxonomy,availability="modeled at quote time")


@router.post("/{symbol}/{day}/{variant}")
def decide(symbol:Pair,day:date,variant:Variant,body:Action,run:str|None=None,policy:Literal["baseline"]="baseline"):
    pin,calendar=run_context(run)
    _,_,cases,_,part,cfg=frame(symbol,day,variant,body.at,calendar,pin)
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
