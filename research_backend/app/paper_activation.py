"""Versioned opt-in paper entry filters. Selection, settlement and risk remain native."""
import asyncio
from typing import Literal

from pydantic import model_validator

from .worker_lifecycle import owned_thread
from . import activation_rules as rules, db, event_store, paper_desk, paper_goals, paper_ledger
from . import paper_session, study_evidence as store, walk_review as review
from .markets import providers
from .markets.contracts import Input, check, digest
from .markets.instrument_registry import Key

PREFIX = store.PREFIX+"activation/"
KIND, STATE, RETENTION = PREFIX+"event",PREFIX+"state",PREFIX+"retention"
ZERO = "0"*64
MAX_STAGE_MS = 7*86400000
FIELDS = ("at_ms","action","reason","symbol","identity","venue","session","report","from_rule","to_rule")


class Change(Input):
    action: Literal["ENABLE","DISABLE","ROLLBACK"]
    revision: Key
    identity: Key | None = None

    @model_validator(mode="after")
    def target(self):
        if (self.identity is not None)!=(self.action=="ROLLBACK"):
            raise ValueError("Select exactly one rollback target")
        return self


def _state(conn):
    latest = store.scan(conn,STATE,reverse=True,limit=1)
    head = store.policy(conn,STATE)
    check((latest[0][0] if latest else None)==head,"Paper filter history changed",409)
    if latest:
        return dict(store.read(head,STATE,latest[0][1]),revision=head)
    return dict(mode="PAPER",order_authority=False,revision=ZERO,enabled=False,enabled_at=None,
                at_ms=0,current={},boundary={},last_change={},cursor=None)


def _save(conn,state,at):
    check(at>=state["at_ms"],"Reversed paper filter clock",409)
    body = dict(state,at_ms=at,previous=state["revision"])
    del body["revision"]
    head = store.append(conn,STATE,at,body)
    store.point(conn,STATE,head)
    return head


def _base(venue):
    return "FX_GAP_V1" if venue=="FX" else "CASH_TREND_V1"


def _event(conn,state,item,at,action,reason,report,*,context=None):
    identity = item["identity"]
    before = state["current"].get(identity)
    previous = store.one(conn,KIND,before) if before else None
    base = _base(item["venue"])
    prior = base+"_MOVE" if previous and previous["action"]=="ACTIVATED" else base
    target = base+"_MOVE" if action in ("STAGED","ACTIVATED") else prior if action=="RETAINED" else base
    row = dict(mode="PAPER",order_authority=False,action=action,reason=reason,at_ms=at,
               identity=identity,venue=item["venue"],symbol=item["symbol"],report=report,
               session=paper_goals.session_id(item,at),previous=before,control=state["revision"],
               from_rule=prior,to_rule=target,context=context)
    key = store.append(conn,KIND,at,row)
    if action in ("STAGED","ACTIVATED"):
        state["current"][identity] = key
    elif action in ("ROLLED_BACK","SUSPENDED"):
        state["current"].pop(identity)
    if action=="ACTIVATED" or (action in ("ROLLED_BACK","SUSPENDED") and prior!=base):
        state["last_change"][paper_desk.FX if item["venue"]=="FX" else paper_desk.CASH] = at
    event_store.emit(conn,key=key,stage="FILTER_"+action,mode="PAPER",at_ms=at,
                     severity="WARNING" if action=="SUSPENDED" else "INFO",
                     symbol=item["symbol"],venue=item["venue"],reason=reason,lesson="agent.abstain")
    return key


def change(req):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = _state(conn)
        check(state["revision"]==req.revision,"Refresh the paper filter controls",409)
        at = providers.now()
        if req.action=="ENABLE":
            desk = paper_desk.settings(conn)
            check(not state["enabled"] and desk["state"]=="RUNNING" and desk["pools"] and desk["at"]<=at and
                  paper_desk.available(conn),"Start the configured paper desk first",409)
            state.update(enabled=True,enabled_at=at,boundary={})
        else:
            check(state["enabled"] and (req.action=="DISABLE" or req.identity in state["current"]),
                  "No matching active or staged rule",409)
            for identity,pin in list(state["current"].items()):
                if req.identity is None or identity==req.identity:
                    previous = store.one(conn,KIND,pin)
                    _event(conn,state,previous,at,"ROLLED_BACK","OPERATOR_"+req.action,previous["report"])
            if req.action=="DISABLE":
                state.update(enabled=False,enabled_at=None,boundary={})
        return _save(conn,state,at)


def rebind(conn,at):
    """Consent applies to the chosen paper pool, never to newly bound symbols."""
    state = _state(conn)
    if state["enabled"]:
        for pin in list(state["current"].values()):
            event = store.one(conn,KIND,pin)
            _event(conn,state,event,at,"ROLLED_BACK","POOL_CHANGED",event["report"])
        state.update(enabled=False,enabled_at=None,boundary={})
    _save(conn,state,at)


def _public(pin,row):
    return dict(id=pin,**{k:row[k] for k in FIELDS})


def snapshot(health,before=None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        state = _state(conn)
        rows = store.scan(conn,KIND,anchor=before,reverse=True,limit=21)
        desk = paper_desk.settings(conn)
        return dict(mode="PAPER",order_authority=False,health=health,revision=state["revision"],
                    configured=bool(desk["pools"]),running=desk["state"]=="RUNNING",enabled=state["enabled"],
                    items=[_public(pin,store.read(pin,KIND,raw)) for pin,raw in rows[:20]],
                    current=[_public(pin,store.one(conn,KIND,pin)) for pin in state["current"].values()],
                    next=rows[19][0] if len(rows)>20 else None)


def _compatible(conn,state,plan,doc):
    desk = paper_desk.settings(conn)
    account,identity = plan["account"],plan["identity"]
    if (not state["enabled"] or state["enabled_at"]>doc["at_ms"] or desk["state"]!="RUNNING"
            or identity not in desk["pools"].get(account,[]) or not paper_desk.available(conn)
            or not doc["audit"] or doc["audit"]["head"]!=store.policy(conn,paper_ledger._record_key(account))
            or plan["settings"]!=review._settings(conn,desk)
            or plan["implementation"]!=review.implementation()):
        return False
    if identity not in state["current"]:
        # A study collected while a different entry policy affected this book is never promoted.
        if state["last_change"].get(account,0)>=plan["registered_ms"]:
            return False
        if any(other in desk["pools"][account] for other in state["current"]):
            return False
    return True


def _sealed(conn,key,protocol):
    check(store.policy(conn,review.KIND+protocol)==key,"Missing sealed review",409)
    doc = store.one(conn,review.KIND,key)
    check(doc["protocol"]==protocol,"Review protocol mismatch",409)
    return doc,store.one(conn,review.REGISTER,protocol)


def _decide(conn,state,key,doc,plan,matched,at):
    check(doc["protocol"]==digest([review.REGISTER,plan]) and key==digest([review.KIND,doc]),
          "Changed paper study",409)
    identity = plan["identity"]
    verdict = rules.assess(doc,plan,matched=matched,enabled=state["enabled"],
                           compatible=_compatible(conn,state,plan,doc),now_ms=at)
    prior = state["current"].get(identity)
    if verdict=="DRIFT" and prior:
        old = store.one(conn,KIND,prior)
        if old["context"]["signature"]==plan["signature"]:
            return _event(conn,state,plan,at,"SUSPENDED","DRIFT",key)
    if verdict=="STAGE" and not prior:
        context = dict(protocol=doc["protocol"],code=plan["implementation"],settings=plan["settings"],
                       signature=plan["signature"],terms=plan["challenger"]["terms"],account=plan["account"])
        return _event(conn,state,plan,at,"STAGED","VALIDATED",key,context=context)
    return _event(conn,state,plan,at,"RETAINED","ALREADY_SELECTED" if verdict=="STAGE" else verdict,key)


def advance(stopping=lambda:False):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        state = _state(conn)
        rows = store.scan(conn,review.KIND,anchor=state["cursor"],limit=1)
        if stopping() or not rows:
            return False
        key = rows[0][0]
        doc,matched = review.replay(conn,key)
        plan = store.one(conn,review.REGISTER,doc["protocol"])
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if stopping() or state["revision"]!=_state(conn)["revision"]:
            return False
        at = providers.now()
        _sealed(conn,key,doc["protocol"])
        _decide(conn,state,key,doc,plan,matched,at)
        state["cursor"] = key
        _save(conn,state,at)
    return True


def _signature(view,lane,config):
    from . import agent_points, candidate_inputs, candidate_trials, shadow_plan
    sample = candidate_inputs.sample(view,lane,config)
    sample["shadow"] = dict(version=shadow_plan.VERSION)
    return agent_points.signature(dict(sample=sample,implementation=candidate_trials.implementation()))


def _deterioration(episodes,identity,since):
    recent = []
    for episode in reversed(episodes):
        if episode["identity"]==identity and episode["opened_ms"]>=since:
            recent.append(episode["native_net"])
            if len(recent)==10:
                break
    if len(recent)>=3 and all(net<0 for net in recent[:3]):
        return "THREE_LOSSES"
    if len(recent)==10 and sum(recent)<0:
        return "NEGATIVE_TEN_TRADES"


def _apply(book,config,lane,view,signal):
    conn,at,identity = book.conn,book.at,lane.identity
    state = _state(conn)
    if not state["enabled"]:
        return None
    check(state["at_ms"]<=at,"Paper filter clock reversed",409)
    item = view["item"]
    session = paper_goals.session_id(item,at)
    pin = state["current"].get(identity)
    if not pin:
        if state["boundary"].get(identity)!=session:
            # Explicit no-change receipt even when no study has completed.
            report = store.append(conn,RETENTION,at,dict(order_authority=False,at_ms=at,identity=identity,
                                  session=session,control=state["revision"],reason="NO_STAGED_CHANGE"))
            _event(conn,state,item,at,"RETAINED","NO_STAGED_CHANGE",report)
            state["boundary"][identity] = session
            _save(conn,state,at)
        return None
    event = store.one(conn,KIND,pin)
    context = event["context"]
    check(event["identity"]==identity and event["session"]<=session and
          event["action"] in ("STAGED","ACTIVATED"),"Inconsistent paper filter",409)
    doc,plan = _sealed(conn,event["report"],context["protocol"])
    check(plan["identity"]==identity and plan["signature"]==context["signature"] and
          plan["challenger"]["terms"]==context["terms"] and doc["report"]["verdict"]=="PASS",
          "Review inputs do not match this entry",409)
    reason = None
    if (context["code"]!=review.implementation() or context["account"]!=config.account.portfolio or
            context["settings"]!=review._settings(conn,paper_desk.settings(conn)) or
            context["signature"]!=_signature(view,lane,config)):
        reason = "CONDITIONS_CHANGED"
    elif event["action"]=="STAGED":
        if event["session"]==session:
            return None
        if at-event["at_ms"]>MAX_STAGE_MS:
            reason = "STAGE_EXPIRED"
    else:
        reason = _deterioration(book.state["episodes"],identity,event["at_ms"])
    if reason:
        _event(conn,state,item,at,"SUSPENDED",reason,event["report"])
        state["boundary"][identity] = session
        _save(conn,state,at)
        return None
    data = view["assessment"]
    move = data["features"]["bid_change"]
    check(move==data["bars"][-1]["bid"]["close"]-data["bars"][0]["bid"]["close"],
          "Changed movement feature",409)
    allowed = rules.permits(item["venue"],item["tick_size"],context["terms"],move)
    if event["action"]=="STAGED":
        pin = _event(conn,state,item,at,"ACTIVATED","NEXT_SESSION",event["report"],context=context)
        state["boundary"][identity] = session
        _save(conn,state,at)
    return dict(receipt=pin,report=event["report"],rule=event["to_rule"],move=move,
                required=context["terms"]["min_move"],skipped=bool(signal and not allowed))


def apply(book,config,lane,view,signal):
    """Guard only an otherwise eligible new bar. Never re-evaluate or cancel existing work."""
    from .paper_budget import Blocked
    book.conn.execute("SAVEPOINT paper_filter")
    try:
        return _apply(book,config,lane,view,signal)
    except Exception:
        book.conn.execute("ROLLBACK TO paper_filter")
        raise Blocked("FILTER_EVIDENCE_UNAVAILABLE") from None
    finally:
        book.conn.execute("RELEASE paper_filter")


class Worker:
    def __init__(self):
        self.health = "WAITING"

    async def run(self,stop):
        while not stop.is_set():
            try:
                self.health = "RECORDED" if await owned_thread(advance,stop.is_set) else "WAITING"
            except Exception:
                self.health = "CHECK_EVIDENCE"
            try:
                await asyncio.wait_for(stop.wait(),timeout=5)
            except TimeoutError:
                pass
