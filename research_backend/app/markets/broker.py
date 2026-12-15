"""Read-only Kite reconciliation. No order transport in this build."""

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from .. import db
from . import providers as p
from .contracts import IST, Input, MarketSide, canonical, check, digest

TERMINAL = {"COMPLETE", "CANCELLED", "REJECTED"}


class Action(Input):
    venue: Literal["NSE","BSE"]
    symbol: str
    action: Literal["ENTRY","MODIFY","CANCEL","REDUCE","PROTECT","FLATTEN"]
    side: MarketSide
    quantity: int = Field(ge=1,le=1000000)
    price: str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,2})?$")
    trigger: str = Field(default="0", pattern=r"^[0-9]{1,8}(\.[0-9]{1,2})?$")
    order: str = Field(default="", pattern=r"^[0-9]{0,32}$")


class Permit(Input):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    phrase: str = Field(max_length=180)


def limit(key):
    x = p.env("KITE_"+key)
    return int(x)*100 if x.isascii() and x.isdigit() and len(x)<=9 else 0


def enabled():
    return False  # No environment override in a research build.


DAILY_STOP = "Daily loss threshold reached"


def freeze(reason="Operator lock"):
    # The daily stop dominates an operator lock regardless of arrival order.
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT payload FROM desk_policy WHERE key='broker_stop'").fetchone()
        previous = json.loads(current[0]) if current else None
        now = p.now()
        lock = {"at": now, "reason": reason}
        if previous and previous["reason"] == DAILY_STOP:
            prior_day = datetime.fromtimestamp(previous["at"] / 1000, IST).date()
            today = datetime.fromtimestamp(now / 1000, IST).date()
            if reason != DAILY_STOP or prior_day >= today:
                lock = previous
        conn.execute("UPDATE desk_command SET status='SUPERSEDED' WHERE status='PREVIEW'")
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES('broker_stop',?)", (canonical(lock),))
    return {"blocked": True, **lock}


def locked():
    return bool(db.one("SELECT 1 FROM desk_policy WHERE key='broker_stop'"))


def integral(price):
    return int((Decimal(str(price))*100).to_integral_value())


async def account(client):
    profile = await p.get(client,"/user/profile")
    name = profile["user_id"]
    if p.env("KITE_USER_ID"):
        check(name == p.env("KITE_USER_ID"), "Connected account differs from pinned user",403)
    book = await p.get(client,"/portfolio/positions")
    orders = await p.get(client,"/orders")
    positions = [dict(exchange=r["exchange"],symbol=r["tradingsymbol"],product=r["product"],
                      quantity=r["quantity"],last=integral(r["last_price"]),pnl=integral(r["pnl"]))
                 for r in book["net"] if r["quantity"]]
    cash = ("NSE","BSE")
    unsupported = any(r["exchange"] not in cash or r["last"]<=0 for r in positions)
    gross = sum(abs(r["quantity"])*r["last"] for r in positions)
    pnl = sum(integral(pos["pnl"]) for pos in book["day"])
    active, recent = [], []
    for order in orders:
        row = dict(id=order["order_id"], symbol=order["tradingsymbol"], exchange=order["exchange"],
                   status=order["status"], quantity=order["quantity"], filled=order["filled_quantity"],
                   price=integral(order["price"]), side=order["transaction_type"], product=order["product"],
                   tag=order.get("tag"), type=order["order_type"], variety=order["variety"],
                   trigger=integral(order.get("trigger_price") or 0))
        recent.append(row)
        if row["status"] not in TERMINAL:
            active.append(row)
            unsupported |= row["exchange"] not in cash or row["price"]<=0
            gross += row["price"] * max(0,row["quantity"]-row["filled"])
    if limit("DAILY_LOSS_INR") and pnl <= -limit("DAILY_LOSS_INR"):
        await asyncio.to_thread(freeze, DAILY_STOP)
    binding = digest(["KITE",name,p.env("KITE_API_KEY")])
    return dict(binding=binding, user=name, positions=positions, gross=gross, pnl=pnl,
                unsupported=unsupported, active=active, orders=recent, direct=enabled(),
                blocked=await asyncio.to_thread(locked))


def projected_gross(book, value, replacing=None):
    reserved = 0
    if replacing is not None:
        matches = [o for o in book["active"] if o["id"] == replacing]
        check(len(matches)==1, "Working order changed",409)
        item = matches[0]
        check(item["type"]=="LIMIT" and item["product"]=="MIS" and item["filled"]==0
              and item["quantity"]>0 and item["price"]>0, "Cannot replace this order",409)
        reserved = item["price"] * item["quantity"]
    check(0 <= reserved <= book["gross"] and value>0,"Invalid exposure snapshot",409)
    return book["gross"] - reserved + value


def allow_entry(book, value, replacing=None):
    check(not book["blocked"] and not book["unsupported"], "New risk blocked by account state",409)
    check(limit("GROSS_INR") and limit("DAILY_LOSS_INR")
          and book["pnl"] > -limit("DAILY_LOSS_INR")
          and projected_gross(book,value,replacing)<=limit("GROSS_INR") and value<=limit("MAX_INR"),
          "Set gross, per-order and daily loss limits and stay within them",409)


async def snapshot(venue):
    async with p.client(venue) as client:
        data = await account(client)
        await asyncio.to_thread(reconcile,data)
        data["audit"] = await asyncio.to_thread(db.rows, """SELECT id,created,status,proof FROM desk_command
            WHERE binding=? AND status!='PREVIEW' ORDER BY created DESC LIMIT 30""", (data["binding"],))
        data["orders"] = data["orders"][-50:]
        data.pop("binding")
        return data


def reconcile(book):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("""SELECT * FROM desk_command WHERE binding=? AND status IN
                   ('SENDING','ACCEPTED','UNKNOWN','OPEN','TRIGGER PENDING')""",(book["binding"],)).fetchall()
        for row in rows:
            packet = json.loads(row["payload"])
            cmd = packet["command"]
            matches = [o for o in book["orders"] if (o["id"]==cmd["order"] if cmd["order"]
                       else o["tag"]==row["id"][:20]) and o["exchange"]==cmd["venue"]
                       and o["symbol"]==cmd["symbol"] and o["product"]=="MIS"]
            if len(matches)!=1:
                continue
            order = matches[0]
            if not 0 <= order["filled"] <= order["quantity"]:
                continue
            if cmd["action"] != "CANCEL":
                size = packet.get("fields",{}).get("quantity",cmd["quantity"])
                if order["side"] != cmd["side"] or order["quantity"] != size:
                    continue
                if order["status"] not in ("REJECTED","CANCELLED") and order["price"] != packet["price"]:
                    continue
            previous = json.loads(row["proof"] or "{}")
            if previous.get("filled",0)>order["filled"] or previous.get("id",order["id"])!=order["id"]:
                continue
            if order["status"] not in TERMINAL:
                if cmd["action"] == "CANCEL" or order["price"]!=packet["price"]:
                    continue
                if order["status"] not in ("OPEN","TRIGGER PENDING"):
                    continue
            conn.execute("UPDATE desk_command SET status=?,proof=? WHERE id=?",
                         (order["status"],canonical(order),row["id"]))


async def prepare(req):
    raise HTTPException(403,"Kite is read-only. Use the paper portfolio.")


async def send(permit):
    raise HTTPException(403,"Real-money dispatch is disabled in this build.")


async def unlock(phrase):
    """Require a flat, reconciled account. Daily stops last at least until the next IST day."""
    lock = db.one("SELECT payload FROM desk_policy WHERE key='broker_stop'")
    check(lock,"No lock to clear",409)
    original = json.loads(lock["payload"])
    if original["reason"] == DAILY_STOP:
        check(datetime.now(IST).date()>datetime.fromtimestamp(original["at"]/1000,IST).date(),
              "Daily loss lock persists through today",409)
    check(p.env("KITE_USER_ID") and phrase=="UNLOCK "+p.env("KITE_USER_ID"),"Confirmation mismatch",409)
    async with p.client("NSE") as client:
        data = await account(client)
    check(not data["active"] and not data["positions"] and limit("DAILY_LOSS_INR")
          and data["pnl"]>-limit("DAILY_LOSS_INR"),"Require a flat account below the loss limit",409)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("""SELECT 1 FROM desk_command WHERE binding=? AND
            status IN ('UNKNOWN','SENDING','ACCEPTED')""",(data["binding"],)).fetchone(),
            "Unresolved instructions require reconciliation",409)
        check(conn.execute("DELETE FROM desk_policy WHERE key='broker_stop' AND payload=?",
                           (lock["payload"],)).rowcount==1,"Lock changed",409)
        conn.execute("UPDATE desk_command SET status='SUPERSEDED' WHERE status='PREVIEW'")
    return {"blocked":False}
