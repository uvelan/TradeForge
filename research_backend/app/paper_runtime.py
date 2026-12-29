"""Lifecycle of the local simulator. Capture ownership and paper consent are separate."""
import asyncio
from copy import deepcopy
import logging
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from . import db, paper_cycle, paper_desk as desk, paper_goals, paper_orders, paper_session
from .markets import instrument_registry as registry, providers, stream_plan
from .markets.contracts import check, digest
from .paper_authority import Guard
from .paper_budget import Blocked, require

router = APIRouter(prefix="/paper-controls",route_class=registry.RegistryRoute)
log = logging.getLogger(__name__)


def _book(conn, name, data):
    book = paper_session.Book(conn,name,uuid4().hex,dict(control=data["revision"]))
    require(book.previous and sorted(book.previous["slots"]) == sorted(data["pools"][name]),
            "CHECK_PAPER_POOL")
    config = paper_orders.Session.model_validate(book.previous["config"])
    require(config.revision == data["plan"] and config.goals, "CHECK_PAPER_POOL")
    return book, config


def _later(conn, config, book, plan):
    if not plan or plan["revision"] != config.revision or not desk.flat(book.state):
        return None
    prior = registry.read(conn,config.registry_id)
    venue = "FX" if config.account.portfolio == desk.FX else "NSE"
    day = stream_plan._day(venue,book.at)
    if day <= prior["day"]:
        return None
    key = registry.current_id(conn,day)
    if not key:
        return None
    current = registry.read(conn,key)
    old = {i["identity"]:i for i in prior["instruments"]}
    new = {i["identity"]:i for i in current["instruments"]}
    items = []
    for lane in config.lanes:
        item = new.get(lane.identity)
        if not item or item["reasons"] or item["mapping_version"] != old[lane.identity]["mapping_version"]:
            return None
        paper_orders.validate(lane,item,day)
        items.append(item)
    if current["created_ms"] > book.at:
        return None
    config.registry_id = key
    return desk.new_slots(items,book.previous["slots"])


def _bind(book, config, name, fences, revalidate):
    if fences is None:
        return
    fence = fences.get(name)
    require(isinstance(fence, Guard), "MISSING_AUTHORITY")
    require(fence.owner_valid(), "OWNER_FENCED")
    binding = fence.binding
    require(binding.pool == name and binding.session == config.registry_id
            and binding.policy == digest(config.model_dump()), "BINDING_CHANGED")
    book.pool_name, book.fence, book.revalidate = name, fence, revalidate


def cycle(conn, data, owners, *, evaluation=None, protect_only=False,
          failure="EVALUATION_CHANGED", stopping=None, fences=None):
    if not data["pools"]:
        return
    revalidate = []
    writers = []
    plan = desk.available(conn)
    for name in data["pools"]:
        book, config = _book(conn,name,data)
        _bind(book, config, name, fences, revalidate)
        if fences is not None:
            writers.append(book.fence)
        require(book.at >= data["at"], "CLOCK_REVERSED")
        book.owners = owners if isinstance(owners,dict) else {}
        book.evaluation = evaluation
        book.failure = failure
        book.stopping = stopping
        book.study = {}
        book.study_enabled = (fences is None and data["state"]=="RUNNING" and not protect_only
                              and not (stopping and stopping()))
        book.protect_only = protect_only
        book.paused = data["state"] == "PAUSED"
        previous = book.previous
        # A new session requires new authority. Never carry a guard across a rollover.
        rollover = _later(conn,config,book,plan) if fences is None else None
        slots = rollover or deepcopy(previous["slots"])
        # A fresh, separately consented observation plan may only reduce the old
        # book under a persistent emergency. Keep the original paper scope pinned.
        active = config
        if plan and data["state"] == "EMERGENCY" and plan["revision"] != config.revision:
            active = config.model_copy(update={"revision":plan["revision"]})
            for slot in slots.values():
                slot["pin"] = None
        for slot in slots.values():
            # A waiting setup needs the entire suffix to detect a breach.
            if not slot["reservation"] and not slot.get("retest"):
                slot["pin"] = None
        results = paper_cycle.advance(book,active,slots,None,data["state"] == "EMERGENCY")
        # Retain changes, new known-at decisions and all economic effects.
        # Do not write an identical idle receipt on every poll or every tick.
        changed = any(s["last_close"] != previous["slots"][k]["last_close"] or
                      s.get("retest") != previous["slots"][k].get("retest") or
                      s["exit"] != previous["slots"][k]["exit"] for k,s in slots.items())
        checkpoint = any(s["reservation"] and s["pin"] and
                         s["pin"]["seq"] - ((previous["slots"][k]["pin"] or {}).get("seq",0)) >= 1024
                         for k,s in slots.items())
        first_error = getattr(book,"study_error",None) and not previous.get("study_error")
        if fences is not None:
            changed |= any(s.get("cancel_wait") != previous["slots"][k].get("cancel_wait") or
                           s.get("unpriced_ms") != previous["slots"][k].get("unpriced_ms") for k,s in slots.items())
        if book.actions or changed or rollover or checkpoint or book.study or first_error or results != previous["results"]:
            book.record(config.model_dump(),slots,results)
    # All native ledger mutations, projections and receipts still share the writer transaction.
    # Raising here rolls them all back. Never treat an ambiguous commit as an authorized retry.
    for writer in writers:
        require(writer.owner_valid(), "OWNER_FENCED")
    for fence, args in revalidate:
        reason = fence(*args)
        if reason is not None:
            raise Blocked(reason)


def _candidates(conn, data, owners, fences=None):
    """Release the read snapshot before scheduling any strategy computation."""
    views = {}
    managing = False
    if data["state"] != "RUNNING":
        return views,managing
    plan = desk.available(conn)
    stamp = providers.now()
    for name in data["pools"]:
        book,config = _book(conn,name,data)
        _bind(book, config, name, fences, [])
        require(book.at >= stamp >= data["at"], "CLOCK_REVERSED")
        book.at,book.owners = stamp,owners if isinstance(owners,dict) else {}
        slots = (_later(conn,config,book,plan) if fences is None else None) or book.previous["slots"]
        for identity,slot in slots.items():
            if slot["reservation"]:
                managing = True
                continue
            try:
                paper_cycle._allowed(book, "INCREASE", identity)
                view = paper_cycle._snapshot(book,config,dict(slot,pin=None),identity)
            except Blocked:
                continue
            cut = view["assessment"]
            if (cut["ready"] and not view.get("break") and not view.get("entry_block")
                    and stamp < view["end"]-config.cutoff_before_ms
                    and cut["primary"]["last_close_ms"] > book.decisions.get(identity,0)
                    and not paper_goals.reason(book.counters,config.goals,view["item"],stamp)):
                views[identity] = view
    return views,managing


def tick(owners, pool=None, stopping=None, *, fences=None):
    """Explicit guard injection for isolated trials only. No route can configure grants."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        initial = desk.settings(conn)
        if not initial["pools"]:
            return "OFF"
        require(initial["profile"] == stream_plan._profile(), "RECONFIRM_PROFILE")
        views,managing = _candidates(conn,initial,owners,fences)
    evaluation = None
    failure = "EVALUATION_CHANGED"
    if views:
        # Settle existing holds and protection first. No callback touches the writer transaction.
        if managing:
            with db.transaction() as conn:
                conn.execute("BEGIN IMMEDIATE")
                current = desk.settings(conn)
                if current["revision"] != initial["revision"]:
                    return "CONTROL_CHANGED"
                cycle(conn,current,owners,protect_only=True,stopping=stopping,fences=fences)
        from . import strategy_dispatch
        owned = pool is None
        if owned:
            from .evaluation_pool import Pool
            pool = Pool()
        try:
            evaluation = strategy_dispatch.validated(strategy_dispatch.configured(pool,views),views)
        except Exception as exc:
            # Keep the protective writer available after an evaluator failure.
            log.exception(
                "Paper evaluator failed (%s)",
                type(exc).__name__,
                exc_info=(type(exc), RuntimeError("redacted"), exc.__traceback__),
            )
            failure = "EVALUATOR_UNAVAILABLE"
        finally:
            if owned:
                pool.close()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        data = desk.settings(conn)
        require(data["profile"] == stream_plan._profile(), "RECONFIRM_PROFILE")
        if data["revision"] != initial["revision"]:
            evaluation = None
        cycle(conn,data,owners,evaluation=evaluation,failure=failure,stopping=stopping,fences=fences)
        return "MONITORING" if desk.available(conn) else "CHECK_OBSERVATION"


def change(req):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        data = desk.change(conn,req,providers.now())
        if req.action=="REBIND":
            from . import paper_activation
            paper_activation.rebind(conn,data["at"])
        if req.action in ("EMERGENCY","PAUSE"):
            for name in data["pools"]:
                book, config = _book(conn,name,data)
                book.goals = config.goals
                slots = deepcopy(book.previous["slots"])
                results = dict(book.previous["results"])
                for identity, slot in slots.items():
                    slot.pop("retest", None)
                    if slot["reservation"] in book.state["pending"]:
                        results[identity] = paper_cycle._cancel(book,slot,req.action)
                    elif slot["reservation"] and req.action == "EMERGENCY":
                        slot["exit"] = "EMERGENCY"
                book.record(config.model_dump(),slots,results)


def snapshot(health):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        data = desk.settings(conn)
        plan = desk.available(conn)
        available = [dict(identity=m["identity"],symbol=m["symbol"],venue=g["venue"])
                     for g in plan["groups"] for m in g["members"]] if plan else []
        rows = []
        for name in data["pools"]:
            book, config = _book(conn,name,data)
            receipt = registry.read(conn,config.registry_id)
            for item in receipt["instruments"]:
                identity = item["identity"]
                if identity not in book.previous["slots"]:
                    continue
                result = book.previous["results"].get(identity,{})
                key = book.previous["slots"][identity]["reservation"]
                pos = book.state["positions"].get(key)
                summary = paper_goals.summary(book.counters,config.goals,item,book.at)
                counter = book.counters.get(identity)
                if (counter and summary["session_id"] != counter["session_id"]
                        and not any(a <= book.at < b for a,b in item["calendar"]["segments"])):
                    summary.update(paper_goals._stats([counter]), session_id=counter["session_id"])
                reason = result.get("blocked") or result.get("reason") or result.get("trigger")
                if not key and summary["reason"]:
                    reason = summary["reason"]
                rows.append(dict(identity=identity,symbol=item["symbol"],venue=item["venue"],
                    evaluation=book.previous["slots"][identity].get("evaluation"),
                    currency=item["currency"],quantity=pos["side"]*pos["quantity"] if pos else 0,
                    status=result.get("status","WAITING"),reason=reason,session_id=summary["session_id"],
                    **{k:summary[k] for k in ("wins","net","attempts","targets","win_target","max_attempts")}))
        if rows and (not plan or data["plan"] != plan["revision"]):
            health = "CHECK_OBSERVATION"
        return dict(mode="PAPER",order_authority=False,configured=bool(data["pools"]),
                    revision=data["revision"],state=data["state"],policy=data["policy"],
                    health=health,lanes=rows,available=available,
                    plan=plan and plan["revision"],registry_id=plan and plan["registry_id"])


class Worker:
    def __init__(self, observer):
        self.observer = observer
        self.health = "STARTING"

    async def run(self, stop):
        from .evaluation_pool import Pool
        pool = Pool(workers=2,capacity=16)
        try:
            await self._monitor(stop,pool)
        finally:
            pool.close()

    async def _monitor(self, stop, pool):
        while not stop.is_set():
            try:
                self.health = await asyncio.to_thread(tick,self.observer.owners,pool,stop.is_set)
            except Exception as exc:
                log.exception(
                    "Paper worker tick failed (%s)",
                    type(exc).__name__,
                    exc_info=(type(exc), RuntimeError("redacted"), exc.__traceback__),
                )
                self.health = "RECONCILE_REQUIRED"
            try:
                await asyncio.wait_for(stop.wait(),timeout=1 if self.health=="OFF" else .5)
            except TimeoutError:
                pass


def _service(request):
    worker = getattr(request.app.state,"paper_worker",None)
    check(worker and not getattr(request.app.state,"desk_preview",False),
          "Open the local interactive terminal for paper controls",403)
    return worker


@router.get("")
def status(request: Request):
    worker = _service(request)
    try:
        return snapshot(worker.health)
    except (Blocked,ValueError,KeyError):
        raise HTTPException(409,"Check paper account and control receipts") from None


@router.post("")
def update(request: Request, req: desk.Change):
    worker = _service(request)
    check(req.action != "RESUME" or worker.health == "MONITORING", "Check paper worker health", 409)
    try:
        change(req)
    except (Blocked,ValidationError):
        raise HTTPException(409,"Reload the controls and check exposure, observation and limits") from None
    return status(request)
