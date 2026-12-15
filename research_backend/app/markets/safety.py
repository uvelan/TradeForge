"""Read-only broker surveillance and transactional emergency controls for paper accounts."""
import asyncio
import json
from collections import defaultdict
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db
from . import broker, providers, calendar, portfolio as pf
from .contracts import IST, Input, canonical, check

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


def audit(conn, account, action, evidence):
    conn.execute("INSERT INTO paper_audit(created,account,action,evidence) VALUES(?,?,?,?)",
                 (providers.now(),account,action,canonical(evidence)))


def exposure(row):
    """Require both the position snapshot and the independent fill ledger to agree."""
    state = json.loads(row["state"])
    book = state["book"]
    positions = book["positions"]
    rules=pf.Rules.model_validate_json(row["config"])
    if not all(k in book for k in ("initial","cash","closed","halted","used","blocked")):
        raise ValueError("incomplete account")
    if not (type(row["cursor"]) is int and 0<=row["cursor"] and type(state["start"]) is int
            and type(state["end"]) is int and 0<=state["start"]<state["end"]<=2**53-1):
        raise ValueError("invalid account cursor or session")
    if not isinstance(positions,dict) or not isinstance(book["fills"],list):
        raise ValueError("incomplete paper book")
    if (type(book["halted"]) is not bool or any(not isinstance(book[k],list) for k in ("closed","used","blocked"))
            or any(type(book[k]) is not int for k in ("cash","initial","day_net","drawdown","peak"))
            or book["initial"]!=rules.capital*100 or book["cash"]-book["initial"]!=book["day_net"]):
        raise ValueError("invalid balances")
    net = defaultdict(int)
    pnl = defaultdict(int)
    opened = {}
    closed = {}
    for fill in book["fills"]:
        s=fill["symbol"]
        if (not isinstance(s,str) or type(fill["side"]) is not int or type(fill["price"]) is not int
                or fill["price"]<=0 or type(fill["at"]) is not int or type(fill["net"]) is not int
                or not isinstance(fill["fees"],dict) or not fill["fees"]
                or any(type(v) is not int or v<0 for v in fill["fees"].values())):
            raise ValueError("invalid fill evidence")
        if fill["side"] not in (-1,1) or type(fill["quantity"]) is not int or fill["quantity"]<=0:
            raise ValueError("invalid fill")
        cost=sum(fill["fees"].values())
        change=fill["side"]*fill["quantity"]
        if fill["reason"]=="ENTRY":
            if s in opened or fill["net"]!=-cost:
                raise ValueError("duplicate or inconsistent entry")
            opened[s]=fill
        else:
            if s not in opened or net[s]*change>=0 or abs(change)>abs(net[s]) or fill["at"]<opened[s]["at"]:
                raise ValueError("exit without exposure")
            if fill["net"]!=(opened[s]["price"]-fill["price"])*change-cost:
                raise ValueError("exit P&L mismatch")
        net[s]+=change
        pnl[s]+=fill["net"]
        if not net[s]:
            closed[s]=(opened[s]["at"],fill["at"],pnl[s],fill["reason"])
    if len(closed)!=len(book["closed"]) or closed!={r["symbol"]:(r["opened"],r["at"],r["net"],r["reason"])
                                                        for r in book["closed"]}:
        raise ValueError("closed trades mismatch")
    for s,position in positions.items():
        if (position["net"]!=pnl[s] or position["entry"]!=opened[s]["price"]
                or position["opened"]!=opened[s]["at"] or position["side"]!=opened[s]["side"]
                or type(position["quantity"]) is not int or position["quantity"]<=0):
            raise ValueError("invalid position evidence")
    if book["initial"]+sum(f["net"] for f in book["fills"])!=book["cash"]:
        raise ValueError("cash ledger mismatch")
    if {s:n for s,n in net.items() if n} != {s:p["side"]*p["quantity"] for s,p in positions.items()}:
        raise ValueError("unreconciled ledger")
    if not isinstance(state["lanes"],dict) or any(not isinstance(l,dict) for l in state["lanes"].values()):
        raise ValueError("invalid instructions")
    if any("pending" in lane and (not isinstance(lane["pending"],dict) or
            not all(k in lane["pending"] for k in ("after","until","side"))) for lane in state["lanes"].values()):
        raise ValueError("invalid pending instruction")
    if state.get("venue") not in ("NSE","BSE") or row["updated"]<row["created"]:
        raise ValueError("incomplete or stale state")
    return state


def blockers(conn):
    result = {}
    for row in conn.execute("SELECT * FROM desk_forward"):
        try:
            state = exposure(row)
            session=conn.execute("SELECT observations,venue FROM market_capture WHERE id=?",
                                 (state.get("exit_session",row["session"]),)).fetchone()
            frozen=conn.execute("""SELECT max(last_seq) FROM paper_batch WHERE account=? AND session=?""",
                (row["id"],state.get("exit_session",row["session"]))).fetchone()[0]
            if (not session or session["venue"]!=state["venue"] or not 0<=row["cursor"]<=session["observations"]
                    or frozen is not None and frozen>row["cursor"]):
                result[row["id"]]="Recording cursor or venue mismatch"
            elif state["book"]["positions"]:
                result[row["id"]] = "Open paper exposure or pending exit"
            elif any(l.get("pending") for l in state["lanes"].values()):
                result[row["id"]] = "Pending entry"
            elif row["status"] not in ("COMPLETE","HALTED","RECONCILED"):
                result[row["id"]] = "Awaiting reconciliation: " + row["status"]
        except (KeyError,TypeError,ValueError,AttributeError):
            result[row["id"]] = "Invalid state or ledger mismatch. Restore verified evidence."
    return result


@router.get("/paper/lock")
def lock_status():
    with db.transaction() as conn:
        conn.execute("BEGIN")
        locked = bool(conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone())
        return dict(locked=locked, blockers=blockers(conn) if locked else {})


@router.post("/paper/emergency")
def emergency():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = providers.now()
        conn.execute("INSERT OR REPLACE INTO desk_policy VALUES('paper_stop',?)",(canonical(now),))
        accounts = conn.execute("SELECT * FROM desk_forward").fetchall()
        for row in accounts:
            try:
                state = json.loads(row["state"])
                for lane in state["lanes"].values():
                    lane.pop("pending",None)
                state["book"]["halted"] = True
                state.setdefault("halt_after",now)
                status = "EXITING" if row["status"] in ("RUNNING","EXITING") else row["status"]
                if status == "EXITING" or state["lanes"] != json.loads(row["state"])["lanes"]:
                    audit(conn,row["id"],"HALT",dict(row))
                    conn.execute("UPDATE desk_forward SET state=?,status=?,updated=? WHERE id=?",
                                 (canonical(state),status,now,row["id"]))
            except (KeyError,TypeError,ValueError,AttributeError):
                audit(conn,row["id"],"DAMAGED",dict(row))
        audit(conn,"*","LOCK",dict(accounts=len(accounts)))
        return {"accounts":len(accounts),"locked":True,"routing":False}


class Resolution(Input):
    account: str
    reason: str = Field(min_length=8,max_length=400)
    session: str | None = None


@router.post("/paper/resolve")
def resolve(req: Resolution):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone(),"Halt first",409)
        row=conn.execute("SELECT * FROM desk_forward WHERE id=?",(req.account,)).fetchone()
        check(row and row["status"] not in ("RUNNING","EXITING"),"Wait for worker settlement",409)
        try:
            state=exposure(row)
        except (ValueError,KeyError,TypeError,AttributeError):
            raise HTTPException(409,"Ledger mismatch. Restore verified evidence.") from None
        check(not any(l.get("pending") for l in state["lanes"].values()),"Pending risk",409)
        now=providers.now()
        cursor=row["cursor"]
        positions=state["book"]["positions"]
        status="RECONCILED"
        if positions:
            session=conn.execute("SELECT * FROM market_capture WHERE id=?",(req.session,)).fetchone()
            check(session and session["state"]=="RUNNING" and session["venue"]==state["venue"]
                  and 0<=now-session["heartbeat"]<=45000 and now<session["deadline"]
                  and set(positions)<=set(json.loads(session["symbols"])),
                  "Choose a fresh same-venue recording covering all open symbols",409)
            start,end=calendar.bounds(state["venue"],datetime.fromtimestamp(now/1000,IST).date())
            check(start.timestamp()*1000<=now<end.timestamp()*1000,"Outside market hours",409)
            pf.tariff(pf.Rules.model_validate_json(row["config"]),state["venue"],now)
            cursor=session["observations"]
            state.update(exit_session=req.session,halt_after=now,start=now,segments=calendar.segments(state["venue"],start.date()),end=int(end.timestamp()*1000),lanes={})
            state["book"]["halted"]=True
            status="EXITING"
        audit(conn,row["id"],status,dict(prior=dict(row),request=req.model_dump()))
        conn.execute("UPDATE desk_forward SET state=?,cursor=?,status=?,updated=? WHERE id=?",
                     (canonical(state),cursor,status,now,row["id"]))
        return {"status":status,"routing":False}


@router.post("/paper/reset")
def reset():
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        reasons=blockers(conn)
        check(not reasons, "Paper lock retained. " + ", ".join(k+" "+v for k,v in reasons.items()),409)
        audit(conn,"*","RESET",{})
        conn.execute("DELETE FROM desk_policy WHERE key='paper_stop'")
        return {"locked":False}
