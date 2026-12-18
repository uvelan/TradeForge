"""Lifecycle of the local simulator. Capture ownership and paper consent are separate."""
import asyncio
from copy import deepcopy
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from . import db, paper_cycle, paper_desk as desk, paper_goals, paper_orders, paper_session
from .markets import instrument_registry as registry, providers, stream_plan
from .markets.contracts import check
from .paper_budget import Blocked, require

router = APIRouter(prefix="/paper-controls",route_class=registry.RegistryRoute)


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


def cycle(conn, data, owners):
    if not data["pools"]:
        return
    plan = desk.available(conn)
    for name in data["pools"]:
        book, config = _book(conn,name,data)
        require(book.at >= data["at"], "CLOCK_REVERSED")
        book.owners = owners
        book.paused = data["state"] == "PAUSED"
        previous = book.previous
        rollover = _later(conn,config,book,plan)
        slots = rollover or deepcopy(previous["slots"])
        # A fresh, separately consented observation plan may only reduce the old
        # book under a persistent emergency. Keep the original paper scope pinned.
        active = config
        if plan and data["state"] == "EMERGENCY" and plan["revision"] != config.revision:
            active = config.model_copy(update={"revision":plan["revision"]})
            for slot in slots.values():
                slot["pin"] = None
        for slot in slots.values():
            # No standing order can depend on intermediate touches here.
            if not slot["reservation"]:
                slot["pin"] = None
        results = paper_cycle.advance(book,active,slots,None,data["state"] == "EMERGENCY")
        # Retain changes, new known-at decisions and all economic effects.
        # Do not write an identical idle receipt on every poll or every tick.
        changed = any(s["last_close"] != previous["slots"][k]["last_close"] or
                      s["exit"] != previous["slots"][k]["exit"] for k,s in slots.items())
        checkpoint = any(s["reservation"] and s["pin"] and
                         s["pin"]["seq"] - ((previous["slots"][k]["pin"] or {}).get("seq",0)) >= 1024
                         for k,s in slots.items())
        if book.actions or changed or rollover or checkpoint or results != previous["results"]:
            book.record(config.model_dump(),slots,results)


def tick(owners):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        if not desk.settings(conn)["pools"]:
            return "OFF"
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        data = desk.settings(conn)
        require(data["profile"] == stream_plan._profile(), "RECONFIRM_PROFILE")
        cycle(conn,data,owners)
        return "MONITORING" if desk.available(conn) else "CHECK_OBSERVATION"


def change(req):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        data = desk.change(conn,req,providers.now())
        if req.action in ("EMERGENCY","PAUSE"):
            for name in data["pools"]:
                book, config = _book(conn,name,data)
                book.goals = config.goals
                slots = deepcopy(book.previous["slots"])
                results = dict(book.previous["results"])
                for identity, slot in slots.items():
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
        while not stop.is_set():
            try:
                self.health = await asyncio.to_thread(tick,self.observer.owners)
            except Exception:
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
