"""Replay-only agent trials. A serial reader resumes at each paper pool's last committed command."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import time

from fastapi import APIRouter, HTTPException, Request

from .worker_lifecycle import owned_thread
from . import candidate_rules, db, holdings, paper_session, study_evidence as evidence
from .markets import providers
from .markets.contracts import check, digest
from .markets.instrument_registry import Key

router = APIRouter(prefix="/candidates",route_class=holdings._PrivateRoute)
KIND = evidence.PREFIX+"trial"
CURSOR = evidence.PREFIX+"trial-cursor/"
ERROR = evidence.PREFIX+"trial-error"
MAX_MS = 500
MAX_REPORTS = 12


def implementation():
    files = ("candidate_rules","candidate_inputs","candidate_trials","paper_baselines","strategy_dispatch",
             "strategy_catalog","strategy_evaluator","fvg","paper_orders","markets/feature_readiness")
    root = Path(__file__).parent
    return digest({name:sha256((root/(name+".py")).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                   for name in files})


def _validate(sample, key, at):
    cut = sample["cut"]
    data = cut["assessment"]
    item = cut["item"]
    check(item["identity"]==key==sample["lane"]["identity"] and sample["symbol"]==item["symbol"]
          and data["at_ms"]==at and data["features"]["spread"]==sample["ask"]-sample["bid"]
          and sample["stream"]["published_ms"]<=at and sample["stream"]["cursor"]<=at
          and sample["parent"]==digest(["M1_V1",sample["market"],sample["issuer"],data["primary"]["last_close_ms"]]),
          "Inconsistent observation",409)


def evaluate(sample,peer,source,account,code):
    """No mutable account or provider is visible to the grammar."""
    result = candidate_rules.generate(sample["cut"],peer["cut"] if peer else None)
    check(result["order_authority"] is False and len(result["trials"])<=candidate_rules.MAX_TRIALS,
          "Candidate budget exceeded",409)
    return dict(order_authority=False,mode="RESEARCH",source=source,account=account,
                parent=sample["parent"],sample=sample,peer=peer,implementation=code,result=result)


def _source(key,kind,raw,code):
    doc = json.loads(raw)
    receipt = doc.pop("receipt")
    check(receipt==digest([kind,doc]) and key==digest([kind,doc["command"]])
          and doc["mode"]=="PAPER" and doc["order_authority"] is False,"Invalid paper receipt",409)
    samples = doc.get("study",{})
    check(len(samples)<=4,"Observation budget exceeded",409)
    for identity,item in samples.items():
        _validate(item,identity,doc["at"])
    rows = []
    for identity,item in sorted(samples.items()):
        peer = next((s for i,s in sorted(samples.items()) if i!=identity and s["issuer"]!=item["issuer"]
                     and s["symbol"]!=item["symbol"] and s["market"]==item["market"]),None)
        rows.append(evaluate(item,peer,receipt,kind.removeprefix(paper_session.PREFIX),code))
    return rows,doc.get("study_error")


def advance(name,stopping=lambda:False):
    """Budget one finite family per symbol. A deadline leaves the whole source eligible for retry."""
    check(name in paper_session.SUPERVISED,"Unknown simulated book")
    kind = paper_session.PREFIX+name
    cursor = CURSOR+name
    with db.transaction() as conn:
        conn.execute("BEGIN")
        prior = evidence.policy(conn,cursor)
        records = evidence.scan(conn,kind,anchor=prior,limit=MAX_REPORTS)
    if not records:
        return 0
    code = implementation()
    until = time.monotonic()+MAX_MS/1000
    produced = 0
    for key,raw in records:
        if stopping() or time.monotonic()>=until:
            break
        trials,error = _source(key,kind,raw,code)
        if stopping() or time.monotonic()>=until:
            break
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if evidence.policy(conn,cursor)!=prior or stopping():
                break
            now = providers.now()
            for row in trials:
                check(row["sample"]["cut"]["assessment"]["at_ms"]<=now,"Research clock reversed",409)
                evidence.append(conn,KIND,now,row)
            if error:
                evidence.append(conn,ERROR,now,dict(order_authority=False,source=key,reason=error))
            evidence.point(conn,cursor,key)
            produced += len(trials)
        prior = key
    return produced


class Worker:
    """Independent, sequential research work. No dependency from the paper monitor."""
    def __init__(self):
        self.health = {name:"IDLE" for name in paper_session.SUPERVISED}

    async def once(self,stop):
        for name in paper_session.SUPERVISED:
            if stop.is_set():
                break
            try:
                count = await owned_thread(advance,name,stop.is_set)
                self.health[name] = "RECORDED" if count else "WAITING"
            except Exception:
                self.health[name] = "CHECK_EVIDENCE"

    async def run(self,stop):
        while not stop.is_set():
            await self.once(stop)
            try:
                await asyncio.wait_for(stop.wait(),timeout=4)
            except TimeoutError:
                pass


def summary(key,row):
    result = row["result"]
    sample = row["sample"]
    return dict(id=key,symbol=sample["symbol"],market=sample["market"],at_ms=sample["cut"]["assessment"]["at_ms"],
                status=sample["status"],count=len(result["trials"]),parent=row["parent"])


@router.get("/health")
def health(request: Request):
    worker = getattr(request.app.state,"trial_worker",None)
    return dict(order_authority=False,states=worker.health if worker else {})


@router.get("")
def history(before: Key | None=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = evidence.scan(conn,KIND,anchor=before,reverse=True,limit=21)
        issues = evidence.scan(conn,ERROR,reverse=True,limit=1)
        return dict(order_authority=False,mode="RESEARCH",items=[
            summary(key,evidence.read(key,KIND,raw)) for key,raw in rows[:20]],
            next=rows[19][0] if len(rows)>20 else None,incomplete=bool(issues))


def display(row,matched):
    return dict(mode=row["mode"],order_authority=False,result=row["result"],input_pin=row["sample"]["cut"]["pin"],
                symbol=row["sample"]["symbol"],min_rr_bps=row["sample"]["min_rr_bps"],
                status=row["sample"]["status"],reason=row["sample"]["reason"],parent=row["parent"],
                implementation=row["implementation"],matched=matched,peer=row["peer"] and row["peer"]["symbol"])


@router.get("/example")
def example(market: str="FX", peer: bool=True):
    from .candidate_example import make
    check(market in ("FX","INDIA"),"Choose FX or India")
    row = make(market,peer)
    return display(row,True)


@router.get("/{key}")
def replay(key: Key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row = evidence.one(conn,KIND,key)
    if row["implementation"]!=implementation():
        return display(row,None)
    try:
        again = evaluate(row["sample"],row["peer"],row["source"],row["account"],implementation())
        check(digest(row)==digest(again),"Offline replay mismatch",409)
    except (ValueError,TypeError,KeyError):
        raise HTTPException(409,"Candidate replay unavailable") from None
    return display(row,True)
