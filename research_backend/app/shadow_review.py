"""Resolve a bounded window once. Keep counterfactuals separate from native paper economics."""
import asyncio
from hashlib import sha256
from pathlib import Path

from fastapi import APIRouter, Request

from .worker_lifecycle import owned_thread
from . import candidate_trials as trials, db, event_store, holdings, paper_ledger
from . import shadow_outcomes, shadow_plan, shadow_quotes, study_evidence as store
from .markets import providers
from .markets.contracts import check, digest
from .markets.instrument_registry import Key


router = APIRouter(prefix="/shadow",route_class=holdings._PrivateRoute)
KIND = store.PREFIX+"outcome"
CURSOR = store.PREFIX+"shadow-cursor"
METHOD = "agent.abstain"


def _version():
    return digest([sha256(Path(path).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                   for path in (__file__,shadow_plan.__file__,shadow_outcomes.__file__,shadow_quotes.__file__)])


def _unknown(reason):
    return dict(status="UNKNOWN",reason=reason,net=None,order_authority=False)


def grade(row, quotes, *, failure=None):
    sample = row["sample"]
    study = sample["shadow"]
    decisions = row["result"]["trials"]
    baseline, = [t for t in decisions if t["role"]=="BASELINE"]
    side = baseline["side"]
    plan = study["plans"].get(side)
    if failure or study["version"]!=shadow_plan.VERSION:
        outcome = _unknown(failure or "RULE_CHANGED")
    elif not side:
        outcome = (dict(status="NO_SETUP",reason=baseline["reason"],net=None,order_authority=False)
                   if baseline["status"]=="NO_SIGNAL" else _unknown("UNAVAILABLE_BASELINE"))
    elif not plan:
        outcome = _unknown(study["reason"] or "PLAN_UNAVAILABLE")
    else:
        outcome = shadow_outcomes.resolve(plan,quotes,at_ms=study["deadline_ms"])
    classified = outcome["status"]
    # A parallel comparison on an actual or already represented event is never a second missed trade.
    # Only durable goal locks can certify a foregone entry. A transient hold,
    # cooldown, sibling lock or capital conflict may clear during this bar.
    durable = sample["status"]=="BLOCKED" and sample.get("reason") in (
        "WIN_TARGET_REACHED","ATTEMPT_LIMIT","LOSS_LIMIT")
    if sample.get("parent_reserved") or sample.get("reservation") or not durable:
        classified = {"MISSED_WINNER":"SHADOW_WIN","AVOIDED_LOSS":"SHADOW_LOSS"}.get(classified,classified)
    outcome["status"] = classified
    rows = []
    for trial in decisions:
        # Native variants are filters only. They can suppress but never reverse the baseline.
        if trial["status"]=="SIGNAL":
            result = outcome if trial["side"]==side else _unknown("SIDE_MISMATCH")
        elif trial["status"]=="NO_SIGNAL":
            result = dict(status="NO_ACTION",reason=trial["reason"],net=0)
        else:
            result = _unknown(trial["reason"])
        rows.append(dict(id=trial["id"],version=trial["version"],status=result["status"],
                         reason=result["reason"],net=result["net"]))
    return dict(status=classified,side=side,plan=plan,outcome=outcome,comparisons=rows)


def _resolve(conn,key,row,now):
    sample = row["sample"]
    study = sample.get("shadow")
    if not study:
        # Older snapshots have no preregistered horizon or cost convention.
        return None
    end = study["deadline_ms"]
    if now<=end:
        return False
    identity = sample["cut"]["item"]["identity"]
    first, = (t for t in row["result"]["trials"] if t["role"]=="BASELINE")
    quotes,error = [],None
    if first["side"] in study["plans"]:
        try:
            quotes = shadow_quotes.load(conn,sample["stream"],identity,end,now)
        except ValueError:
            error = "TAPE_UNAVAILABLE"
    result = grade(row,quotes,failure=error)
    at = sample["cut"]["assessment"]["at_ms"]
    return dict(mode="SHADOW",order_authority=False,source=key,parent=row["parent"],
                symbol=sample["symbol"],venue=sample["cut"]["item"]["venue"],identity=identity,
                market=sample["market"],scale=sample["scale"],session=sample["session"],
                decision_ms=at,deadline_ms=end,recorded_ms=now,version=study["version"],code=_version(),
                account=row["account"],reservation=sample.get("reservation"),
                original=sample["status"],blocked=sample["reason"],evaluation=sample.get("evaluation"),
                quote_digest=digest(quotes),observations=len(quotes),
                last_seq=quotes[-1]["seq"] if quotes else sample["stream"]["seq"],**result)


def advance(stopping=lambda:False):
    """Read and verify away from the writer. Publish one result and cursor atomically."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        prior = store.policy(conn,CURSOR)
        rows = store.scan(conn,trials.KIND,anchor=prior,limit=1)
        if not rows or stopping():
            return False
        key,raw = rows[0]
        row = store.read(key,trials.KIND,raw)
        now = providers.now()
        result = _resolve(conn,key,row,now)
    if result is False or stopping():
        return False
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if store.policy(conn,CURSOR)!=prior or stopping():
            return False
        if result is not None:
            # Only the serialized writer clock can establish prior availability.
            published = providers.now()
            check(published>=now,"Reversed shadow publication clock",409)
            result["recorded_ms"] = published
            pin = store.append(conn,KIND,published,result)
            if result["status"] not in ("NO_SETUP","SHADOW_WIN","SHADOW_LOSS"):
                event_store.emit(conn,key=pin,at_ms=published,mode="RESEARCH",stage="SHADOW_REVIEW",
                                 severity="INFO",symbol=result["symbol"],venue=result["venue"],
                                 reason=result["status"],lesson=METHOD)
        store.point(conn,CURSOR,key)
    return True


class Worker:
    def __init__(self):
        self.health = "WAITING"

    async def run(self,stop):
        while not stop.is_set():
            try:
                worked = await owned_thread(advance,stop.is_set)
                self.health = "RECORDED" if worked else "WAITING"
            except Exception:
                self.health = "CHECK_EVIDENCE"
            try:
                await asyncio.wait_for(stop.wait(),timeout=2)
            except TimeoutError:
                pass


def actual(conn,row):
    """Join only confirmed economic events under the original paper reservation."""
    key = row["reservation"]
    if not key:
        return dict(status="NO_LINKED_RESERVATION",fills=[],source="PAPER")
    kind = paper_ledger._record_key(row["account"])
    state,head,_,at,commands,_ = paper_ledger._load(conn,kind)
    check(state and at>=row["decision_ms"],"Missing paper source",409)
    fills = []
    status = None
    for action,data,receipt in commands.values():
        if receipt.get("reservation")!=key:
            continue
        if action=="RESERVE":
            check(data["quote"]["identity"]==row["identity"],"Paper instrument mismatch",409)
        if receipt["status"]=="REJECTED":
            continue
        status = receipt["status"]
        if action=="FILL":
            fills.append(dict(event=data["action"],at_ms=data["quote"]["observed_ms"],price=data["price"],
                              quantity=data["quantity"],fee=data["fee"],receipt=receipt["receipt"]))
    check(status,"Unverified paper reservation",409)
    resolved = next((p for p in state["episodes"] if p["reservation"]==key),None)
    if resolved:
        net = resolved["native_net"]
        status = "WIN" if net>0 else "LOSS" if net<0 else "BREAKEVEN"
    else:
        net = None
    return dict(status=status,source="PAPER",currency=state["account"]["currency"],head=head,as_of_ms=at,
                net_minor=net,fees_minor=sum(r["fee"] for r in fills),fills=fills)


def _summary(key,data):
    return dict(id=key,**{k:data[k] for k in ("symbol","venue","parent","decision_ms","status","original")})


@router.get("")
def history(before: Key | None=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = store.scan(conn,KIND,anchor=before,reverse=True,limit=21)
        return dict(mode="SHADOW",order_authority=False,items=[
            _summary(key,store.read(key,KIND,raw)) for key,raw in rows[:20]],
            next=rows[19][0] if len(rows)>20 else None)


@router.get("/health")
def health(request: Request):
    return dict(order_authority=False,state=getattr(getattr(request.app.state,"shadow_worker",None),"health","OFF"))


@router.get("/example")
def example(case:str="MISSED_WINNER"):
    from .shadow_example import example as run
    return run(case)


@router.get("/{key}")
def detail(key: Key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        row = store.one(conn,KIND,key)
        trial = store.one(conn,trials.KIND,row["source"])
        check(row["parent"]==trial["parent"],"Parent mismatch",409)
        return dict(row,id=key,actual=actual(conn,row))
