"""Manual handoff to Kite or a bounded OANDA practice request. No automated routing."""

import asyncio
import json
import re
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import Field

from .. import db
from . import providers as feed, broker, calendar
from .contracts import Input, Instrument, MarketSide, Selection, canonical, check, units


class Ticket(Instrument):
    side: MarketSide
    quantity: int = Field(ge=1, le=1000000)
    price: str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,5})?$")
    stop: str | None = Field(default=None, pattern=r"^[0-9]{1,3}(\.[0-9]{1,5})?$")
    target: str | None = Field(default=None, pattern=r"^[0-9]{1,3}(\.[0-9]{1,5})?$")


class Confirm(Input):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    phrase: str = Field(min_length=5, max_length=80)


def number(key):
    value = feed.env(key)
    return int(value) if re.fullmatch("[1-9][0-9]{0,8}", value) else 0


def enabled(venue):
    if not feed.configured(venue):
        return False
    if venue != "FX":
        return bool(feed.env("KITE_HANDOFF") == "REVIEW_ONLY" and number("KITE_MAX_INR")
                    and broker.limit("GROSS_INR") and broker.limit("DAILY_LOSS_INR")
                    and feed.env("KITE_USER_ID") and not broker.enabled())
    return (feed.env("OANDA_PRACTICE_ORDERS") == "MANUAL" and
            number("OANDA_MAX_UNITS") > 0 and number("OANDA_MAX_RISK_USD") > 0)


def guard(req):
    check(enabled(req.venue), "Order preparation disabled in server settings", 403)
    if req.venue != "FX":
        check(req.stop is None and req.target is None, "Kite limit handoff has no attached protection")
        check(units(req.price, 100) * req.quantity <= 100 * number("KITE_MAX_INR"),
              "Ticket exceeds the configured INR limit")
        calendar.window(req.venue)
        check(not broker.locked(), "Broker desk locked",409)
    else:
        check(req.symbol in ("EURUSD", "GBPUSD"), "Practice orders support EURUSD and GBPUSD")
        check(req.quantity <= number("OANDA_MAX_UNITS"), "Practice quantity exceeds server limit")
        check(req.stop and req.target, "Practice orders require a stop and target")


def money(price, scale):
    return format(Decimal(price) / scale, "f")


async def validate(req, client):
    guard(req)
    tick = 1
    if req.venue != "FX":
        book = await broker.account(client)
        broker.allow_entry(book, units(req.price,100)*req.quantity)
        _, tick = (await feed.instruments(client, [req.symbol], req.venue))[req.symbol]
    else:
        account = (await feed.get(client, feed.account_path() + "/summary"))["account"]
        check(account["currency"] == "USD" and not account.get("mt4AccountID"),
              "Require a non-MT4 USD practice account")
        check(int(account["openTradeCount"]) == 0 and int(account["pendingOrderCount"]) == 0,
              "Practice account must be flat with no pending orders", 409)
    selection = Selection(venue=req.venue, symbols=[req.symbol])
    q, = await feed.snapshot(client, selection)
    check(q["quality"] == "OBSERVED" and 0 <= feed.now() - q["observed"] <= 5000,
          "A recent two-sided quote is required", 409)
    price = units(req.price, req.scale)
    check(price % tick == 0, "Limit price is off the instrument tick grid")
    sign = 1 if req.side == "BUY" else -1
    ref = q["ask"] if sign == 1 else q["bid"]
    check(abs(price - ref) * 10000 <= ref * 50, "Price is more than 0.5% from the quote")
    check((q["ask"] - q["bid"]) * 10000 <= ref * 25, "Spread exceeds the desk limit")
    if req.venue == "FX":
        stop, target = units(req.stop, req.scale), units(req.target, req.scale)
        check((price - ref) * sign >= 0 and (target - price) * sign > 0
              and (q["bid" if sign == 1 else "ask"] - stop) * sign > 0,
              "Invalid practice price bound, stop or target")
        check(abs(price - stop) * req.quantity <= number("OANDA_MAX_RISK_USD") * req.scale,
              "Planned stop loss exceeds the practice budget. Gap risk is additional.")
    return q


def save_ticket(key, req, q, phrase):
    stamp = feed.now()
    payload = dict(request=req.model_dump(), quote=q, phrase=phrase)
    with db.transaction() as conn:
        conn.execute("INSERT INTO market_ticket VALUES(?,?,?,?,?,?)",
                     (key, req.venue, feed.identity(req.venue), canonical(payload), stamp, stamp + 30000))
    return dict(payload, id=key, expires=stamp + 30000)


async def preview(req):
    async with feed.client(req.venue) as client:
        quote = await validate(req, client)
    label = "DEMO" if req.venue == "FX" else "REAL KITE " + req.venue
    phrase = f"{label} {req.side} {req.quantity} {req.symbol} {req.price}"
    return await asyncio.to_thread(save_ticket, uuid4().hex, req, quote, phrase)


def lookup(key):
    row = db.one("SELECT * FROM market_ticket WHERE id=?", (key,))
    check(row and row["binding"] == feed.identity(row["venue"]), "Ticket unavailable for this profile", 404)
    return row, json.loads(row["payload"])


def reserve(key, req, q, checked_after):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row, payload = read_locked(conn, key)
        stamp = feed.now()
        check(row["binding"] == feed.identity(req.venue) and payload["request"] == req.model_dump()
              and row["created"] <= stamp < row["expires"] and 0 <= stamp - q["observed"] <= 5000,
              "Ticket expired or quote changed. Prepare again.", 409)
        guard(req)
        if req.venue != "FX":
            check(not conn.execute("SELECT 1 FROM desk_policy WHERE key='broker_stop'").fetchone(),
                  "Broker desk locked",409)
        check(not conn.execute("SELECT 1 FROM market_ticket_event WHERE ticket=?", (key,)).fetchone(),
              "Ticket already used. Check the broker before another request.", 409)
        if req.venue == "FX":
            intervening = conn.execute("""SELECT 1 FROM market_ticket_event e JOIN market_ticket t ON t.id=e.ticket
                WHERE t.binding=? AND t.venue='FX' AND e.rowid>? LIMIT 1""",
                (row["binding"], checked_after)).fetchone()
            check(not intervening, "Account activity changed while checking the quote. Preview again.", 409)
            pending = conn.execute("""SELECT 1 FROM market_ticket t JOIN market_ticket_event e ON e.ticket=t.id
                WHERE t.venue='FX' AND t.binding=? AND e.phase='CLAIMED' AND NOT EXISTS
                (SELECT 1 FROM market_ticket_event f WHERE f.ticket=t.id AND f.phase IN
                ('FILLED','CANCELLED','REJECTED','RECONCILED'))""", (row["binding"],)).fetchone()
            check(not pending, "Resolve the previous practice request with the broker first", 409)
        conn.execute("INSERT INTO market_ticket_event VALUES(?,?,?,?)", (key, "CLAIMED", canonical(q), stamp))


def read_locked(conn, key):
    row = conn.execute("SELECT * FROM market_ticket WHERE id=?", (key,)).fetchone()
    check(row, "Ticket not found", 404)
    return row, json.loads(row["payload"])


def record(key, phase, evidence):
    with db.transaction() as conn:
        conn.execute("INSERT INTO market_ticket_event VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                     (key, phase, canonical(evidence), feed.now()))
    return dict(id=key, status=phase, evidence=evidence)


def basket(key, req):
    return dict(exchange=req.venue, tradingsymbol=req.symbol, transaction_type=req.side,
                product="MIS", order_type="LIMIT", price=units(req.price, 100) / 100,
                quantity=req.quantity, validity="DAY", variety="regular", tag=key[:20], readonly=True)


def practice_order(key, req):
    return {"order": dict(type="MARKET", instrument=feed.pair(req.symbol),
                          units=str(req.quantity if req.side == "BUY" else -req.quantity),
                          priceBound=money(units(req.price, req.scale), req.scale),
                          timeInForce="FOK", positionFill="OPEN_ONLY",
                          stopLossOnFill={"price": req.stop}, takeProfitOnFill={"price": req.target},
                          clientExtensions={"id": "TF" + key})}


async def confirm(command):
    key = command.id
    row, payload = await asyncio.to_thread(lookup, key)
    check(feed.now() < row["expires"] and command.phrase == payload["phrase"],
          "Confirmation mismatch or expired preview", 409)
    req = Ticket.model_validate(payload["request"])
    checked_after = await asyncio.to_thread(db.one, "SELECT coalesce(max(rowid),0) AS n FROM market_ticket_event")
    async with feed.client(req.venue) as client:
        quote = await validate(req, client)
        await asyncio.to_thread(reserve, key, req, quote, checked_after["n"])
        if req.venue != "FX":
            result = await asyncio.to_thread(record, key, "PREPARED", {"tag": key[:20]})
            return dict(result, api_key=feed.env("KITE_API_KEY"), basket=[basket(key, req)])
        # Exactly one dispatch attempt. A network ambiguity blocks further demo dispatches.
        try:
            response = await client.post(feed.account_path() + "/orders", json=practice_order(key, req))
            data = response.json()
            if response.status_code == 201 and "orderFillTransaction" in data:
                fill = data["orderFillTransaction"]
                status, proof = "FILLED", {"id": fill["orderID"], "units": fill["units"], "price": fill["price"]}
            elif response.status_code == 201 and "orderCancelTransaction" in data:
                status, proof = "CANCELLED", {"id": data["orderCancelTransaction"]["orderID"]}
            elif response.status_code == 400 and "orderRejectTransaction" in data:
                status, proof = "REJECTED", {"id": data["orderRejectTransaction"]["id"]}
            else:
                status, proof = "UNKNOWN", {}
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            status, proof = "UNKNOWN", {}
        return await asyncio.to_thread(record, key, status, proof)


def recent(venue):
    if not feed.configured(venue):
        return []
    rows = db.rows("""SELECT t.id,t.created,t.payload,e.phase,e.payload AS evidence FROM market_ticket t
            JOIN market_ticket_event e ON e.rowid=(SELECT max(x.rowid) FROM market_ticket_event x WHERE x.ticket=t.id)
            WHERE t.binding=? AND t.venue=? ORDER BY t.rowid DESC LIMIT 30""", (feed.identity(venue), venue))
    return [dict(id=r["id"], created=r["created"], status=r["phase"], evidence=json.loads(r["evidence"]),
                 request=json.loads(r["payload"])["request"]) for r in rows]


async def reconcile(key):
    row, payload = await asyncio.to_thread(lookup, key)
    req = Ticket.model_validate(payload["request"])
    used = await asyncio.to_thread(db.one, "SELECT 1 FROM market_ticket_event WHERE ticket=?", (key,))
    check(used, "Unused ticket", 409)
    async with feed.client(req.venue) as client:
        if req.venue == "FX":
            data = await feed.get(client, feed.account_path() + "/orders/@TF" + key)
            order = data["order"]
            check(order["instrument"] == feed.pair(req.symbol) and
                  order["clientExtensions"]["id"] == "TF" + key and
                  int(order["units"]) == req.quantity * (1 if req.side == "BUY" else -1),
                  "Broker identity mismatch", 409)
            proof = {"id": order["id"], "state": order["state"]}
            if order["state"] in ("FILLED", "CANCELLED"):
                await asyncio.to_thread(record, key, "RECONCILED", proof)
            return proof
        orders = await feed.get(client, "/orders")
        matches = [o for o in orders if o.get("tag") == key[:20]]
        check(len(matches) == 1, "No unique match in today's Kite order book. Check Kite directly.", 409)
        order = matches[0]
        check(order["exchange"] == req.venue and order["tradingsymbol"] == req.symbol
              and order["transaction_type"] == req.side and order["quantity"] == req.quantity
              and order["product"] == "MIS" and order["order_type"] == "LIMIT"
              and units(order["price"], 100) == units(req.price, 100), "Kite ticket mismatch", 409)
        proof = dict(id=order["order_id"], state=order["status"], filled=order["filled_quantity"],
                     average=str(order["average_price"]))
        await asyncio.to_thread(record, key, "KITE_" + str(feed.now()), proof)
        return proof
