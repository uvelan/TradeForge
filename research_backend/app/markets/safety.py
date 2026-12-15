"""Read-only broker surveillance and transactional emergency controls for paper accounts."""
import asyncio
import json
from collections import defaultdict

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db
from . import broker, providers
from .contracts import Input, canonical, check

router = APIRouter()


def inspect(book):
    """Compute close instructions for review only. Never route them."""
    reservations = defaultdict(list)
    for order in book["active"]:
        reservations[order["exchange"], order["symbol"], order["product"]].append(order)
    exits, warnings = [], []
    for position in book["positions"]:
        key = position["exchange"], position["symbol"], position["product"]
        working = reservations[key]
        side = "SELL" if position["quantity"] > 0 else "BUY"
        size = abs(position["quantity"])
        protective = [o for o in working if o["type"] in ("SL", "SL-M") and
                      o["side"] == side and o["status"] == "TRIGGER PENDING" and o["trigger"] > 0]
        covered = sum(max(0, o["quantity"]-o["filled"]) for o in protective)
        if covered != size or len(working) != len(protective):
            warnings.append(f"{key[0]} {key[1]} {key[2]} · verify stop coverage and competing orders")
        exits.append(dict(exchange=key[0], symbol=key[1], product=key[2], quantity=size,
                          side=side, pending_stop_units=covered,
                          recheck_after_cancel=bool(working)))
    if book["unsupported"]:
        warnings.append("Unpriced or unsupported exposure")
    if book["blocked"]:
        warnings.append("Local risk lock")
    if broker.limit("GROSS_INR") and book["gross"] > broker.limit("GROSS_INR"):
        warnings.append("Gross exposure over limit")
    return dict(cancel_review=[o["id"] for o in book["active"]], exits=exits,
                warnings=warnings, routing=False, observed=providers.now())


class Monitor:
    def __init__(self):
        self.task = None
        self.result = {"state": "OFF"}

    async def shutdown(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        self.result = {"state":"OFF"}

    async def poll(self):
        while True:
            try:
                book = await asyncio.wait_for(broker.snapshot("NSE"), timeout=20)
                self.result = dict(state="READ_ONLY", **inspect(book),
                                   gross=book["gross"], pnl=book["pnl"])
            except Exception:
                self.result = dict(state="UNAVAILABLE", observed=providers.now(),
                                   warnings=["Check account at broker. No fresh snapshot."])
            await asyncio.sleep(15)


monitor = Monitor()


@router.post("/surveillance")
async def surveillance(enabled: bool):
    if enabled:
        check(providers.configured("NSE") and providers.env("KITE_USER_ID"),
              "A configured, pinned read-only account is required",403)
        if not monitor.task or monitor.task.done():
            monitor.result = {"state":"STARTING"}
            monitor.task = asyncio.create_task(monitor.poll())
    else:
        await monitor.shutdown()
    return monitor.result


@router.get("/surveillance")
def status():
    result = monitor.result
    if result["state"] == "READ_ONLY" and not 0 <= providers.now()-result["observed"] <= 40000:
        return {"state":"STALE","warnings":["Refresh account in Kite"]}
    return result


class Replacement(Input):
    order: str = Field(pattern=r"^[0-9]{1,32}$")
    price_paise: int = Field(ge=1, le=10**10)


@router.post("/exposure")
async def estimate(req: Replacement):
    book = await broker.snapshot("NSE")
    order = next((o for o in book["active"] if o["id"] == req.order), None)
    check(order, "Order unavailable",409)
    value = order["quantity"] * req.price_paise
    gross = broker.projected_gross(book, value, req.order)
    try:
        broker.allow_entry(book,value,req.order)
        reason = None
    except HTTPException as exc:
        reason = exc.detail
    return dict(current=book["gross"], projected=gross, blocked=reason, routing=False)


@router.post("/paper/emergency")
def emergency():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = providers.now()
        accounts = conn.execute("SELECT * FROM desk_forward WHERE status IN ('RUNNING','EXITING')").fetchall()
        for row in accounts:
            state = json.loads(row["state"])
            for lane in state["lanes"].values():
                lane.pop("pending",None)
            state["book"]["halted"] = True
            state.setdefault("halt_after",now)
            state.pop("liquidations",None)
            conn.execute("UPDATE desk_forward SET state=?,status='EXITING',updated=? WHERE id=?",
                         (canonical(state),now,row["id"]))
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES('paper_stop',?)",(canonical(now),))
        return {"accounts":len(accounts),"locked":True,"routing":False}


@router.post("/paper/reset")
def reset():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("SELECT 1 FROM desk_forward WHERE status IN ('RUNNING','EXITING')").fetchone(),
              "Wait for pending paper exits",409)
        conn.execute("DELETE FROM desk_policy WHERE key='paper_stop'")
        return {"locked":False}
