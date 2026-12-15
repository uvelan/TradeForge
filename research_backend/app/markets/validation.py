"""Versioned cash rules, chronological model selection, sensitivity and paper drift."""
import json
import random
from collections import defaultdict
from datetime import datetime
from itertools import product
from statistics import median, correlation
from math import comb
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db
from . import portfolio as pf, providers, tape
from .contracts import IST, Input, canonical, check, digest

router=APIRouter()


class Save(Input):
    venue: Literal["NSE","BSE"]
    name: str = Field(min_length=2,max_length=72)
    expected: int = Field(ge=0)
    rules: pf.Rules


@router.post("/cash-rules")
def save(req: Save):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        last=conn.execute("""SELECT revision,id FROM cash_rule WHERE venue=? AND name=?
                         ORDER BY revision DESC LIMIT 1""",(req.venue,req.name)).fetchone()
        check(req.expected==(last[0] if last else 0),"Strategy changed. Reload before saving.",409)
        body=dict(venue=req.venue,name=req.name,revision=req.expected+1,
                  parent=last[1] if last else None,rules=req.rules.model_dump())
        key=digest(body)
        conn.execute("INSERT INTO cash_rule VALUES(?,?,?,?,?,?)",
                     (key,req.venue,req.name,body["revision"],canonical(body),providers.now()))
        return dict(body,id=key)


@router.get("/cash-rules")
def library(venue:Literal["NSE","BSE"], before:int=2**53-1):
    out=[]
    for row in db.rows("SELECT rowid,id,payload FROM cash_rule WHERE venue=? AND rowid<? ORDER BY rowid DESC LIMIT 100",
                       (venue,before)):
        body=json.loads(row["payload"])
        check(digest(body)==row["id"],"Rule digest mismatch",409)
        out.append(dict(body,id=row["id"],cursor=row["rowid"]))
    return out


class Validation(pf.Run):
    train: int = Field(default=10,ge=2,le=120)
    test: int = Field(default=5,ge=1,le=60)
    paths: int = Field(default=1000,ge=100,le=5000)
    ruin_pct: int = Field(default=30,ge=1,le=100)


def bootstrap(outcomes,capital,paths,ruin_pct,seed,block=1):
    if len(outcomes)<2:
        return None
    rng=random.Random(seed)
    losses,terminal=[],[]
    breaches=0
    for _ in range(paths):
        pnl=peak=dd=0
        breached=False
        for i in range(len(outcomes)):
            if i%block==0:
                offset=rng.randrange(len(outcomes))
            pnl+=outcomes[(offset+i%block)%len(outcomes)]
            peak=max(peak,pnl)
            dd=max(dd,peak-pnl)
            if -100*pnl>=capital*ruin_pct:
                breached=True
            if pnl<=-capital:
                break
        breaches+=breached
        losses.append(dd)
        terminal.append(pnl)
    return dict(paths=paths,sessions=len(outcomes),ruin_pct=ruin_pct,breaches=breaches,
                p95_drawdown=sorted(losses)[(95*paths-1)//100],median_net=median(terminal),
                block=block,model="Circular daily blocks, fixed exposure, no compounding" if block>1 else "IID daily net resampling, fixed exposure, no compounding")


def significance(outcomes,trials):
    # Diagnostic only. Selection never sees out-of-sample results.
    wins=sum(x>0 for x in outcomes)
    n=sum(x!=0 for x in outcomes)
    raw=sum(comb(n,i) for i in range(wins,n+1))/(2**n) if n else None
    return dict(nonzero=n,wins=wins,trials=trials,one_sided=raw,
                bonferroni=min(1,raw*trials) if raw is not None else None)


def dependence(days):
    # Net of costs, including zero on observed days without a trade.
    names=sorted(set().union(*(d.keys() for d in days)))
    pairs=[]
    for i,left in enumerate(names):
        for right in names[i+1:]:
            shared=[(d[left],d[right]) for d in days if left in d and right in d]
            if len(shared)<3:
                continue
            x,y=zip(*shared)
            if len(set(x))>1 and len(set(y))>1:
                pairs.append(dict(symbols=[left,right],days=len(x),rho=round(correlation(x,y),4),
                                  joint_losses=sum(a<0 and b<0 for a,b in shared)))
    adverse=sum(min((d[s] for d in days if s in d),default=0) for s in names
                if any(d.get(s,0)<0 for d in days))
    return dict(pair_count=len(pairs),highest=sorted(pairs,key=lambda p:-p["rho"])[:10],
                simultaneous_worst=adverse if days else None)


@router.post("/walk-forward")
def walk(req: Validation):
    check(not req.holdout,"Walk-forward defines its own test windows")
    venue,sessions=pf.load_sessions(req)
    days=sorted(sessions)
    check(len(days)>=req.train+req.test,"Need at least one complete training and test window")
    starts=list(range(req.train,len(days)-req.test+1,req.test))
    check(sum(sum(len(sessions[d]) for d in days[i-req.train:i]) for i in starts)<=1600,
          "Reduce overlapping training days or stocks")
    folds=[]
    results=[]
    daily=[]
    for offset in starts:
        past=days[offset-req.train:offset]
        future=days[offset:offset+req.test]
        candidates=[]
        for kind,window in product(("RANGE","TREND","VWAP"),(10,15,30)):
            rules=req.rules.model_copy(update=dict(signal=kind,window=window))
            run=req.model_copy(update=dict(rules=rules))
            summary=pf.simulate(run,venue,{d:sessions[d] for d in past})["periods"]["development"]["summary"]
            candidates.append(dict(signal=kind,window=window,summary=summary,
                score=summary["net"]-summary["drawdown"] if summary["trades"]>=3 else None))
        valid=[r for r in candidates if r["score"] is not None]
        fold=dict(train=past,test=future,grid=candidates,selected=None)
        folds.append(fold)
        if not valid:
            fold["status"]="INSUFFICIENT_TRAINING"
            continue
        best=max(valid,key=lambda c:c["score"])
        chosen=req.rules.model_copy(update={k:best[k] for k in ("signal","window")})
        tested=pf.simulate(req.model_copy(update=dict(rules=chosen)),venue,{d:sessions[d] for d in future})
        summary=tested["periods"]["development"]["summary"]
        scores=[item["score"] for item in valid]
        fold.update(status="TESTED",selected=best,holdout=summary,
                    sensitivity=best["score"]-median(scores),positive_variants=sum(s>0 for s in scores),
                    deterioration=summary["expectancy"]-best["summary"]["expectancy"]
                    if summary["expectancy"] is not None else None)
        daily.extend(d["by_symbol"] for d in tested["days"])
        results.extend(d["net"] for d in tested["days"])
    request=req.model_dump()
    return tape.report("WALK",dict(version=4,dependence=dependence(daily),
        sign_test=significance(results,sum(len(f["grid"]) for f in folds)),request=request,venue=venue,folds=folds,
        universe="Reconstructed membership subset" if req.membership else "Selected instruments, survivorship unknown",
        unused_tail=days[starts[-1]+req.test:],tested_days=len(results),
        net=sum(results) if results else None,
        attempted_variants=sum(len(fold["grid"]) for fold in folds),
        block_stress=bootstrap(results,req.rules.capital*100,req.paths,req.ruin_pct,digest(request),min(5,max(1,len(results)//2))),
        simulation=bootstrap(results,req.rules.capital*100,req.paths,req.ruin_pct,digest(request))))


def sample_key(provider,segments):
    # Capture lanes and historical sources must use the same provider and
    # the same civil windows. No minute bars are synthesized across breaks.
    return (provider,tuple((a%86400000,b-a) for a,b in segments))


def holdout_key(conn,report,dates):
    ids=report["request"]["ids"]
    rows=conn.execute("""SELECT provider,day,json_extract(payload,'$.segments') segments,
        json_extract(payload,'$.start') opening,json_extract(payload,'$.through') closing
        FROM market_hours WHERE id IN (SELECT value FROM json_each(?)) AND day>=?""",
        (canonical(ids),dates[0]["day"])).fetchall()
    if len(rows)!=sum(len(d["symbols"]) for d in dates):
        return None
    keys={sample_key(r["provider"],json.loads(r["segments"]) if r["segments"] else
                     [[r["opening"],r["closing"]]]) for r in rows}
    return next(iter(keys)) if len(keys)==1 else None


def complete_coverage(state, symbols):
    lanes = state["lanes"]
    segments = state.get("segments", [])
    if len(segments) > 1:
        # Eligibility accepts only in-session observations in increasing time.
        # Each bucket is counted once, even after a position has closed.
        expected = sum((end - start) // 60000 for start, end in segments)
        counts = state.get("observed_minutes", {})
        return expected > 0 and all(counts.get(symbol) == expected for symbol in symbols)
    return all(lanes.get(s, {}).get("bars") and
               isinstance(lanes[s]["bars"], list) and isinstance(lanes[s]["bars"][0], list) and
               lanes[s]["bars"][0][:1] == [state["opening"]] and
               lanes[s].get("last_observed", 0) >= state["end"] - 60000 for s in symbols)


@router.get("/drift")
def drift(venue:Literal["NSE","BSE"]):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        try:
            return drift_snapshot(conn, venue)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
            raise HTTPException(409, "Invalid stored drift evidence") from None


def drift_snapshot(conn, venue):
    baselines={}
    for item in conn.execute("""SELECT id FROM desk_report WHERE kind='PORTFOLIO'
            AND CASE WHEN json_valid(payload) THEN
                json_extract(payload,'$.venue')=? AND json_type(payload,'$.periods.holdout')='object'
                ELSE 1 END
            ORDER BY rowid DESC""", (venue,)):
        report=tape.read_report(conn, item["id"])
        if report.get("quarantined") or report.get("version")!=4 or report["venue"]!=venue:
            continue
        holdout=report["periods"].get("holdout")
        if not holdout or not holdout["summary"]["trades"]:
            continue
        config=pf.Rules.model_validate(report["request"]["rules"]).model_dump()
        dates=[d for d in report["days"] if d["period"]=="holdout"]
        symbols=sorted(set(s for d in dates for s in d["symbols"]))
        if all(sorted(d["symbols"])==symbols for d in dates):
            period=holdout_key(conn,report,dates)
            if not period:
                continue
            identity=digest([config,symbols,period])
            baselines.setdefault(identity,[]).append((item["id"],dates[-1]["day"],holdout["summary"],len(dates)))
    output=[]
    pools=defaultdict(list)
    for row in conn.execute("""SELECT f.*,c.symbols,c.provider FROM desk_forward f JOIN market_capture c ON c.id=f.session
            WHERE c.venue=? ORDER BY f.created DESC, f.id DESC""",(venue,)):
        from . import safety
        try:
            state=safety.exposure(row)
            config=pf.Rules.model_validate_json(row["config"]).model_dump()
            observed=pf.metrics(state["book"])
        except (ValueError,KeyError,TypeError,AttributeError):
            output.append(dict(account=row["id"],day="Unknown",status="INVALID_LEDGER",
                               comparable=False,eligibility="RESEARCH_ONLY"))
            continue
        key=digest([config,sorted(json.loads(row["symbols"])),sample_key(row["provider"],state.get("segments",[]))])
        day=datetime.fromtimestamp(state["start"]/1000,IST).date().isoformat()
        base=next((v for v in baselines.get(key,[]) if v[1]<day),None)
        item=dict(account=row["id"],day=day,forward=observed,status="NO_COMPATIBLE_BASELINE")
        # Only full, gap-free automated sessions with equivalent time coverage can promote.
        comparable=(state.get("version")==5 and state.get("opening")==state["start"]
                    and row["status"] in ("COMPLETE","HALTED") and not state.get("ignored") and not state.get("interrupted")
                    and not config["manual_paper"]
                    and complete_coverage(state, json.loads(row["symbols"])))
        if comparable:
            from . import forward
            try:
                proof=forward.replay(row["id"],row["session"],row["cursor"],snapshot=conn,final=True)
                comparable=proof.get("observed_minutes")==state.get("observed_minutes") and all(proof["book"][k]==state["book"][k] for k in ("cash","closed","fills","positions"))
            except (HTTPException,KeyError,ValueError,TypeError):
                comparable=False
        item.update(comparable=comparable,eligibility="RESEARCH_ONLY")
        if base and comparable and observed["net"] is not None:
            pools[base[0]].append((day,observed,base[2],base[3],row["id"]))
            if not observed["trades"]:
                item.update(baseline=base[0],status="NO_TRADES")
                output.append(item)
                continue
            change=observed["expectancy"]-base[2]["expectancy"]
            item.update(baseline=base[0],delta=change,history=base[2],
                        status="SMALL_SAMPLE" if min(observed["trades"],base[2]["trades"])<30
                        else "DETERIORATION" if change<0 else "STABLE_OR_HIGHER")
        output.append(item)
    for key,items in pools.items():
        if len(items)<2:
            continue
        # No repeated or overlapping days. Multiple accounts can replay the same source.
        if len({item[0] for item in items})!=len(items):
            continue
        baseline=items[0][2]
        n=sum(x[1]["trades"] for x in items)
        if not n:
            continue
        delta=round(sum(x[1]["net"] for x in items)/n-baseline["expectancy"],2)
        enough=min(n,baseline["trades"])>=30 and min(len(items),items[0][3])>=5
        eligible=enough and delta>=0 and baseline["expectancy"]>0
        output.insert(0,dict(eligibility="PAPER_ELIGIBLE" if eligible else "DEMOTED" if enough else "RESEARCH_ONLY",
                             accounts=sorted(x[4] for x in items),account="Pooled "+key,day=f"{len(items)} days",trades=n,delta=delta,
                             baseline=key,status="SMALL_SAMPLE" if not enough
                             else "DETERIORATION" if delta<0 else "STABLE_OR_HIGHER"))
    for item in output:
        if item["status"]=="DETERIORATION":
            key=digest(item)
            item.update(alert=key,acknowledged=bool(conn.execute("SELECT 1 FROM drift_ack WHERE id=?",(key,)).fetchone()))
    return output


@router.post("/drift/{key}/ack")
def acknowledge(key:str,venue:Literal["NSE","BSE"]):
    item=next((v for v in drift(venue) if v.get("alert")==key),None)
    check(item,"Drift evidence has changed",409)
    with db.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO drift_ack VALUES(?,?,?)",(key,providers.now(),canonical(item)))
    return dict(alert=key,acknowledged=True)



class DraftRequest(Input):
    description: str = Field(min_length=12, max_length=1800)
    rules: pf.Rules


class SignalDraft(Input):
    supported: bool
    signal: Literal["RANGE", "VWAP", "TREND"]
    side: Literal["BUY", "SELL", "BOTH"]
    window: int = Field(ge=5, le=60)
    volume_pct: int = Field(ge=100, le=1000)
    structure: list[pf.Structure] = Field(max_length=8)


@router.post("/cash-rules/draft")
async def draft(req: DraftRequest):
    from . import review
    check(not req.rules.manual_paper, "Choose an automated paper ruleset")
    answer = await review.complete({"role": "user", "content": req.description},
                                   schema=SignalDraft.model_json_schema())
    try:
        selection = SignalDraft.model_validate(answer["candidate"])
        check(selection.supported, "Unsupported or ambiguous setup. Clarify the entry conditions.")
        changes = selection.model_dump(exclude={"supported"})
        candidate = pf.Rules.model_validate({**req.rules.model_dump(), **changes})
    except ValueError:
        raise HTTPException(422, "Draft rejected. Use supported entry conditions and bounds.") from None
    return dict(model=answer["model"], rules=candidate.model_dump(), changes=changes,
                verified=False, routing=False)
