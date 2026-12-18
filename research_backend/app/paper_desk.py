"""Explicit local paper opt-in. The two native accounts share at most four active slots."""
import json
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator

from . import event_store, paper_baselines, paper_goals, paper_orders, paper_session
from .markets import instrument_registry as registry, stream_plan
from .markets.contracts import Input, canonical, digest
from .markets.stream_integrity import sequence
from .paper_budget import Account, require

KIND = "PAPER_DESK_V1"
EMPTY = dict(state="OFF", revision="0"*64, policy=None, pools={}, plan=None, profile=None)
FX, CASH = paper_session.SUPERVISED


class Limits(Input):
    win_target: paper_goals.Count
    max_attempts: paper_goals.Count
    retry_ms: paper_goals.Delay
    min_rr_bps: int = Field(ge=1, le=1_000_000)
    usd_cents: int = Field(ge=10000, le=10**10)
    inr_paise: int = Field(ge=10000, le=10**10)

    @model_validator(mode="after")
    def bounds(self):
        if self.win_target > self.max_attempts:
            raise ValueError("Win target exceeds attempt limit")
        return self


class Change(Input):
    revision: registry.Key
    action: Literal["ENABLE","PAUSE","RESUME","EMERGENCY","REBIND"]
    consent: bool = False
    plan: registry.Key | None = None
    registry_id: registry.Key | None = None
    identities: list[registry.Key] = Field(default_factory=list,max_length=4)
    policy: Limits | None = None

    @model_validator(mode="after")
    def validate_request(self):
        if self.action in ("ENABLE","REBIND"):
            if not (self.consent and self.plan and self.registry_id and self.identities
                    and len(set(self.identities)) == len(self.identities)):
                raise ValueError("Select and confirm active paper instruments")
        elif self.consent or self.plan or self.registry_id or self.identities:
            raise ValueError("Unexpected control fields")
        if (self.action == "ENABLE") != bool(self.policy):
            raise ValueError("Set limits once at activation")
        return self


def settings(conn):
    row = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {sequence(conn)} DESC LIMIT 1",
                       (KIND,)).fetchone()
    head = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (KIND,)).fetchone()
    if not row and not head:
        return EMPTY
    require(row and head and row[0] == head[0], "CONTROL_HEAD_CHANGED")
    data = json.loads(row[1])
    require(digest([KIND, data]) == row[0], "CONTROL_HEAD_CHANGED")
    return dict(data, revision=row[0])


def save(conn, data, action, now):
    receipt = dict(data, previous=data["revision"], at=now)
    del receipt["revision"]
    pin = digest([KIND, receipt])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",(pin,KIND,now,canonical(receipt)))
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",(KIND,pin))
    stage = dict(ENABLE="ENABLED",PAUSE="PAUSED",RESUME="RESUMED",EMERGENCY="EMERGENCY",REBIND="REBOUND")[action]
    event_store.emit(conn,key=pin,stage="PAPER_"+stage,mode="PAPER",at_ms=now,
                     severity="CRITICAL" if action=="EMERGENCY" else "INFO",lesson="paper.reservations.v1")
    return dict(receipt, revision=pin)


def available(conn):
    try:
        plan = stream_plan.read(conn)
        if plan["enabled"] and plan["profile"] == stream_plan._profile():
            return plan
    except HTTPException:
        pass
    return None


def _config(name, items, policy, plan, receipt):
    fx = name == FX
    capital = policy.usd_cents if fx else policy.inr_paise
    account = Account(portfolio=name, currency="USD" if fx else "INR", capital=capital,
                      risk_limit=capital//50, order_risk_limit=capital//100,
                      daily_loss_limit=capital//50, drawdown_limit=capital//20,
                      min_rr_bps=policy.min_rr_bps)
    goals = paper_goals.Policy(win_target=policy.win_target,max_attempts=policy.max_attempts,
                               retry_ms=policy.retry_ms,loss_limit=capital//50)
    lanes = []
    for item in items:
        tick = item["tick_size"]
        stop = max(1,100//tick) if fx else max(20,100//tick)
        lane = paper_orders.Lane(identity=item["identity"],quantity=1000 if fx else 1,
                    stop_ticks=stop,target_ticks=stop*3,max_spread_ticks=10,
                    fee_cents_per_lot=350 if fx else None)
        paper_orders.validate(lane, item, receipt["day"])
        lanes.append(lane)
    return paper_orders.Session(account=account,goals=goals,lanes=lanes,registry_id=receipt["id"],
                                revision=plan["revision"])


def flat(state):
    return not any(state[k] for k in ("pending", "positions", "unsettled"))


def new_slots(items, old=None):
    result = {}
    for item in items:
        key = item["identity"]
        prior = (old or {}).get(key, {})
        result[key] = dict(definition=paper_baselines.definition(item),pin=None,reservation=None,
                attempted=0,last_close=prior.get("last_close"),exit=None,depth={})
    return result


def _bind(conn, data, req, plan, now):
    require(plan and plan["revision"] == req.plan and plan["registry_id"] == req.registry_id, "PLAN_CHANGED")
    receipt = registry.read(conn, req.registry_id)
    require(receipt["created_ms"] <= now and registry.current_id(conn, receipt["day"]) == receipt["id"],
            "REGISTRY_CHANGED")
    indexed = {i["identity"]:i for i in receipt["instruments"]}
    require(set(req.identities) <= indexed.keys(), "UNKNOWN_IDENTITY")
    policy = req.policy or Limits.model_validate(data["policy"])
    pools = {}
    for name in (FX,CASH):
        items = [indexed[k] for k in sorted(req.identities) if (indexed[k]["venue"]=="FX") == (name==FX)]
        if not items:
            continue
        session = _config(name,items,policy,plan,receipt)
        book = paper_session.Book(conn,name,uuid4().hex,dict(control=req.action))
        if book.previous:
            require(req.action == "REBIND" and flat(book.state), "RECONCILE_FIRST")
            require(book.state["account"] == session.account.model_dump(), "POOL_CHANGED")
        else:
            book.post("CREATE",session.account)
        slots = new_slots(items,book.previous and book.previous["slots"])
        book.record(session.model_dump(),slots,{})
        pools[name] = [i["identity"] for i in items]
    return dict(data,plan=req.plan,pools=pools,profile=plan["profile"],policy=policy.model_dump())


def change(conn, req, now):
    data = settings(conn)
    require(data["revision"] == req.revision, "CONTROL_CHANGED")
    require(data.get("at",0) <= now, "CLOCK_REVERSED")
    plan = available(conn)
    action, state = req.action, data["state"]
    transitions = dict(OFF={"ENABLE":"RUNNING"}, RUNNING={"PAUSE":"PAUSED","EMERGENCY":"EMERGENCY"},
                       PAUSED={"RESUME":"RUNNING","REBIND":"PAUSED","EMERGENCY":"EMERGENCY"},
                       EMERGENCY={"PAUSE":"PAUSED","RESUME":"RUNNING"})
    require(action in transitions[state], "INVALID_CONTROL")
    if action in ("RESUME","REBIND") or state == "EMERGENCY":
        for name in data["pools"]:
            book = paper_session.Book(conn,name,uuid4().hex,{})
            require(book.previous and (action=="RESUME" and state=="PAUSED" or flat(book.state)),
                    "RECONCILE_FIRST")
    if action in ("ENABLE","REBIND"):
        data = _bind(conn,data,req,plan,now)
    elif action == "RESUME":
        require(plan and plan["revision"] == data["plan"] and plan["profile"] == data["profile"], "PLAN_CHANGED")
    return save(conn,dict(data,state=transitions[state][action]),action,now)
