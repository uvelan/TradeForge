"""Operator-only Kite order lifecycle. Every mutation consumes a separate preview."""

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import Field

from .. import db
from . import calendar, providers as p
from .contracts import IST, Input, MarketSide, Selection, canonical, check, digest, units, valid_symbol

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
    return bool(p.env("KITE_DIRECT")=="MANUAL" and p.env("KITE_USER_ID") and
                all(limit(k) for k in ("MAX_INR","GROSS_INR","DAILY_LOSS_INR")))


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


def allow_entry(book, value):
    check(not book["blocked"] and not book["unsupported"], "New risk blocked by account state",409)
    check(limit("GROSS_INR") and limit("DAILY_LOSS_INR")
          and book["pnl"] > -limit("DAILY_LOSS_INR")
          and book["gross"]+value<=limit("GROSS_INR") and value<=limit("MAX_INR"),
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
            if order["status"] not in TERMINAL:
                if cmd["action"] == "CANCEL" or order["price"]!=packet["price"]:
                    continue
                if order["status"] not in ("OPEN","TRIGGER PENDING"):
                    continue
            conn.execute("UPDATE desk_command SET status=?,proof=? WHERE id=?",
                         (order["status"],canonical(order),row["id"]))


async def plan(client, req, book):
    check(enabled(), "Manual order API is disabled",403)
    check(valid_symbol(req.venue,req.symbol), "Invalid symbol")
    action = req.action
    matches = [o for o in book["active"] if o["symbol"]==req.symbol and o["exchange"]==req.venue]
    pos = next((r["quantity"] for r in book["positions"] if r["exchange"]==req.venue and
                r["symbol"]==req.symbol and r["product"]=="MIS"),0)
    item = next((o for o in matches if o["id"]==req.order),None)
    if action in ("CANCEL","MODIFY"):
        check(item and item["product"]=="MIS" and item["variety"]=="regular",
              "Choose an active regular MIS order",409)
        if action=="CANCEL":
            return dict(command=req.model_dump(), price=item["price"], method="DELETE", fields={},
                        reference=item, phrase=f"CANCEL {req.order} {req.symbol}")
        check(item["type"] in ("LIMIT","SL") and item["filled"]==0 and item["quantity"]==req.quantity
              and item["side"]==req.side and len(matches)==1 and (item["type"]=="SL" or not pos),
              "Use an unfilled standalone entry or an unfilled protective stop",409)
    else:
        check(not req.order and not matches, "Cancel other pending orders on this symbol first",409)
    tightening = action=="MODIFY" and item["type"]=="SL"
    reducing = action in ("REDUCE","PROTECT","FLATTEN") or tightening
    calendar.window(req.venue, reducing)
    size = req.quantity
    if reducing:
        check(pos and req.side==("SELL" if pos>0 else "BUY"),"Choose the current closing side",409)
        size = abs(pos) if action=="FLATTEN" else req.quantity
        check(size<=abs(pos),"Exit would reverse exposure",409)
    else:
        check(not pos, "Position already open",409)
    _, tick = (await p.instruments(client,[req.symbol],req.venue))[req.symbol]
    q, = await p.snapshot(client,Selection(venue=req.venue,symbols=[req.symbol]))
    check(q["quality"]=="OBSERVED" and 0<=p.now()-q["observed"]<=5000, "Require a fresh two-sided quote",409)
    price = units(req.price,100)
    buy = req.side=="BUY"
    ref = q["ask"] if buy else q["bid"]
    check(price % tick==0, "Off-grid limit")
    fields = dict(tradingsymbol=req.symbol, exchange=req.venue, transaction_type=req.side, quantity=size,
                  product="MIS", order_type="LIMIT", validity="DAY", price=req.price)
    if action=="PROTECT" or tightening:
        trigger = units(req.trigger,100)
        check(trigger%tick==0 and (price>=trigger>ref if buy else price<=trigger<ref),
              "Check stop trigger and execution limit")
        if tightening:
            check((trigger<item["trigger"] if buy else trigger>item["trigger"]),
                  "Protective stop must tighten toward the market",409)
        fields.update(order_type="SL",trigger_price=req.trigger)
    else:
        check(abs(price-ref)*200 <= ref, "Limit more than 0.5% from current quote")
    if not reducing:
        check((q["ask"]-q["bid"])*400 <= ref,"Spread above desk limit")
        allow_entry(book,max(price,ref)*size)
    if action=="MODIFY":
        fields = {k:v for k,v in fields.items() if k in ("price","trigger_price","order_type")}
    suffix = (" STOP " + req.trigger if "trigger_price" in fields else "") + (" " + req.order if req.order else "")
    return dict(command=req.model_dump(),price=price,method="PUT" if action=="MODIFY" else "POST",
                fields=fields,position=pos,reference=item,reducing=reducing,
                phrase=f"REAL {action} {req.venue} {req.side} {size} {req.symbol} {req.price}" + suffix)


def stage(binding, packet):
    key = uuid4().hex
    stamp = p.now()
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_command VALUES(?,?,?,?,'PREVIEW',NULL)",
                     (key,binding,stamp,canonical(packet)))
    return dict(packet,id=key,expires=stamp+30000)


async def prepare(req):
    async with p.client(req.venue) as client:
        book = await account(client)
        packet = await plan(client,req,book)
        return await asyncio.to_thread(stage,book["binding"],packet)


def claim(row):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        action = json.loads(row["payload"])["command"]["action"]
        if action in ("ENTRY","MODIFY") and not json.loads(row["payload"]).get("reducing"):
            check(not conn.execute("SELECT 1 FROM desk_policy WHERE key='broker_stop'").fetchone(),
                  "Desk locked",409)
        check(not conn.execute("""SELECT 1 FROM desk_command WHERE binding=? AND id!=? AND
              (status IN ('SENDING','UNKNOWN','ACCEPTED') OR (status!='PREVIEW' AND created>=?))""",
              (row["binding"],row["id"],row["created"])).fetchone(),
              "Refresh broker status and prepare again. Unresolved requests block dispatch.",409)
        conn.execute("UPDATE desk_command SET status='SUPERSEDED' WHERE binding=? AND id!=? AND status='PREVIEW'",
                     (row["binding"],row["id"]))
        check(0<=p.now()-row["created"]<30000 and
              conn.execute("UPDATE desk_command SET status='SENDING' WHERE id=? AND status='PREVIEW'",
                           (row["id"],)).rowcount==1,"Preview expired or consumed",409)


def finish(key,status,proof):
    with db.transaction() as conn:
        conn.execute("UPDATE desk_command SET status=?,proof=? WHERE id=? AND status='SENDING'",
                     (status,canonical(proof),key))
    return dict(id=key,status=status,proof=proof)


async def send(permit):
    row = await asyncio.to_thread(db.one,"SELECT * FROM desk_command WHERE id=?",(permit.id,))
    check(row and row["status"]=="PREVIEW","Unavailable preview",409)
    packet = json.loads(row["payload"])
    check(permit.phrase==packet["phrase"],"Confirmation mismatch",409)
    req = Action.model_validate(packet["command"])
    async with p.client(req.venue) as client:
        book = await account(client)
        check(book["binding"]==row["binding"] and await plan(client,req,book)==packet,
              "Order, position or user changed. Preview again.",409)
        await asyncio.to_thread(claim,row)
        path = "/orders/regular" + ("/"+req.order if req.order else "")
        fields = packet["fields"]
        if packet["method"]=="POST":
            fields["tag"] = permit.id[:20]
        try:
            response = await client.request(packet["method"],path,data=fields or None)
            result = response.json()
            if response.is_success and result["status"]=="success" and result["data"]["order_id"]:
                status,proof="ACCEPTED",{"id":result["data"]["order_id"]}
            elif response.status_code in (400,403,422) and result.get("status")=="error":
                status,proof="REJECTED",{"code":response.status_code}
            else:
                status,proof="UNKNOWN",{}
        except (httpx.HTTPError,KeyError,ValueError,TypeError):
            status,proof="UNKNOWN",{}
        return await asyncio.to_thread(finish,permit.id,status,proof)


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
