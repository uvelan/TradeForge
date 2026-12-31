"""Reproducible shadow selection with no calls from the execution loop."""
import asyncio
from hashlib import sha256
from pathlib import Path

from fastapi import APIRouter, Request

from .worker_lifecycle import owned_thread
from . import agent_points as points, agent_score, agent_selection, candidate_trials as trials
from . import db, holdings, shadow_review, study_evidence as store
from .markets.contracts import check, digest
from .markets.instrument_registry import Key
from .markets import providers

router = APIRouter(prefix="/selection",route_class=holdings._PrivateRoute)
KIND = store.PREFIX+"selection"
CURSOR = store.PREFIX+"selection-cursor"
MAX_AGE = 14*86400000


def implementation():
    return digest([sha256(Path(p).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                   for p in (__file__,agent_selection.__file__,agent_score.__file__,points.__file__)])


def _universe(sample):
    cut = sample["cut"]
    item = cut["item"]
    data = cut["assessment"]
    spread = sample["ask"]-sample["bid"]
    max_spread = sample["lane"]["max_spread_ticks"]*item["tick_size"]
    age = data["primary"]["age_ms"]
    eligible = sample["bid"] > 0 and max_spread > 0 and 0 <= spread <= max_spread and 0 <= age <= 10000
    quality = max(1,10000-5000*spread//max_spread-age//2) if eligible else 0
    return dict(identity=item["identity"],symbol=item["symbol"],venue=item["venue"],
                issuer=sample["issuer"],group="USD" if item["venue"]=="FX" else "INDIA",
                quality=quality,locked=sample["status"]!="RESERVED",review_ms=sample["review_ms"])


def compute(cohort, *, recorded, code):
    """Compare only rows from the same known-at paper decision. Never replace an active position."""
    samples = [trial["sample"] for trial,_ in cohort]
    first = samples[0]
    at = first["cut"]["assessment"]["at_ms"]
    occupied = first["occupied"]
    cap = first["max_slots"]
    universe,rows,metrics,sources,alternatives = [],[],{},[],[]
    current = trials.implementation()
    for trial,prior in sorted(cohort,key=lambda pair:pair[0]["sample"]["cut"]["item"]["identity"]):
        sample = trial["sample"]
        data = sample["cut"]["assessment"]
        check(trial["source"]==cohort[0][0]["source"] and data["at_ms"]==at<=recorded
              and sample["occupied"]==occupied and sample["max_slots"]==cap and
              trial["result"]["order_authority"] is False,"Inconsistent candidate cohort",409)
        member = _universe(sample)
        universe.append(member)
        pins = [pin for pin,_ in prior]
        sources.append(dict(symbol=sample["symbol"],input=sample["cut"]["pin"],parent=sample["parent"],
                            source=trial["source"],original=sample["status"],reason=sample.get("reason"),
                            identity=member["identity"],history=pins))
        if trial["implementation"]==current:
            expected = trials.evaluate(sample,trial["peer"],trial["source"],trial["account"],current)
            check(digest(trial)==digest(expected),"Trial result mismatch",409)
        for t in trial["result"]["trials"]:
            if t["status"]!="SIGNAL":
                alternatives.append(dict(symbol=sample["symbol"],version=t["version"],reason=t["reason"]))
                continue
            proof = digest([code,t["id"],sample["cut"]["pin"],pins])
            score = agent_score.score(points.series(prior,t["id"]),at_ms=at)
            reason = score["reason"]
            recent = score["latest_deadline_ms"]
            if recent is not None and at-recent>MAX_AGE:
                reason = "STALE_SCORE"
            if trial["implementation"]!=current:
                reason = "RULE_CHANGED"
            if sample["shadow"]["deadline_ms"]<=at or t["side"] not in sample["shadow"]["plans"]:
                reason = "OUTSIDE_WINDOW"
            metrics[proof] = dict(score,trial=t["id"],latest_ms=recent)
            rows.append(dict(identity=member["identity"],version=t["version"],definition=t["definition"],
                             parent=sample["parent"],side=t["side"],cutoff_ms=data["primary"]["last_close_ms"],
                             at_ms=at,score_bps=score["score_bps"] if reason=="QUALIFIED" else None,
                             reason=reason,evidence=proof))
    inputs = dict(at_ms=at,universe=universe,occupied=occupied,max_slots=cap)
    verdict = agent_selection.select(rows,**inputs)
    return dict(mode="SHADOW",order_authority=False,promotion_authority=False,at_ms=at,recorded_ms=recorded,
                implementation=code,sources=sources,alternatives=alternatives,metrics=metrics,
                inputs=inputs,rows=rows,verdict=verdict)


def _source(conn):
    old = store.policy(conn,CURSOR)
    batch = store.scan(conn,trials.KIND,anchor=old,limit=5)
    if not batch:
        return old,old,None
    cohort,ids = [],[]
    resolver = shadow_review._version()
    for pin,raw in batch:
        row = store.read(pin,trials.KIND,raw)
        if cohort and row["source"]!=cohort[0][0]["source"]:
            break
        check(len(cohort)<4,"Oversized selection",409)
        ids.append(pin)
        sample = row["sample"]
        if "occupied" not in sample:
            return old,pin,None
        at = sample["cut"]["assessment"]["at_ms"]
        signals = any(t["status"]=="SIGNAL" for t in row["result"]["trials"])
        cohort.append((row,points.prior(conn,row,at,resolver) if signals else []))
    return old,ids[-1],(cohort,ids)


def advance(stopping=lambda:False):
    """Advance evidence first. If behind, catch up before evaluating a new selection."""
    if points.advance(stopping):
        return True
    with db.transaction() as conn:
        conn.execute("BEGIN")
        before,after,batch = _source(conn)
    if after==before or stopping():
        return False
    report = None
    if batch:
        cohort,ids = batch
        report = compute(cohort,recorded=providers.now(),code=implementation())
        report["trial_keys"] = ids
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if store.policy(conn,CURSOR)!=before or stopping():
            return False
        if report:
            store.append(conn,KIND,report["recorded_ms"],report)
        store.point(conn,CURSOR,after)
    return True


class Worker:
    def __init__(self):
        self.health = "WAITING"

    async def run(self,stop):
        while not stop.is_set():
            try:
                done = await owned_thread(advance,stop.is_set)
                self.health = "RECORDED" if done else "WAITING"
            except Exception:
                self.health = "CHECK_EVIDENCE"
            try:
                await asyncio.wait_for(stop.wait(),timeout=3)
            except TimeoutError:
                pass


def public(report,matched):
    return dict(mode=report["mode"],order_authority=False,at_ms=report["at_ms"],matched=matched,
                implementation=report["implementation"],verdict=report["verdict"],metrics=report["metrics"],
                alternatives=report["alternatives"],sources=[{k:v for k,v in source.items() if k!="history"}
                                                          for source in report["sources"]])


@router.get("/health")
def health(request: Request):
    worker = getattr(request.app.state,"rank_worker",None)
    return dict(state=getattr(worker,"health","OFF"),order_authority=False)


@router.get("")
def history(before: Key | None=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = store.scan(conn,KIND,anchor=before,reverse=True,limit=21)
        items = []
        for key,raw in rows[:20]:
            data = store.read(key,KIND,raw)
            items.append(dict(id=key,symbols=[r["symbol"] for r in data["sources"]],at_ms=data["at_ms"],
                              reason=data["verdict"]["reason"]))
        return dict(items=items,next=rows[19][0] if len(rows)>20 else None,order_authority=False)


@router.get("/example")
def example(case:str="CONCENTRATION"):
    from .agent_examples import build
    return public(build(case),True)


@router.get("/{key}")
def detail(key: Key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        doc = store.one(conn,KIND,key)
        if doc["implementation"]!=implementation():
            return public(doc,None)
        cohort = []
        for trial_key in doc["trial_keys"]:
            trial = store.one(conn,trials.KIND,trial_key)
            identity = trial["sample"]["cut"]["item"]["identity"]
            source, = [s for s in doc["sources"] if s["identity"]==identity]
            prior = points.reopen(conn,trial,source["history"],doc["at_ms"])
            if trial["implementation"]!=trials.implementation():
                return public(doc,None)
            cohort.append((trial,prior))
    again = compute(cohort,recorded=doc["recorded_ms"],code=doc["implementation"])
    check(digest(dict(again,trial_keys=doc["trial_keys"]))==digest(doc),"Ranking replay mismatch",409)
    return public(doc,True)
