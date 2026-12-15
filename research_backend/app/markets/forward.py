"""Paper-only forward accounts. Consume committed sequences, never call a broker."""

import asyncio
import json
import logging
from datetime import datetime
from uuid import uuid4

from pydantic import Field

from .. import db
from . import calendar, portfolio as pf, providers, store, tape
from .contracts import IST, Input, canonical, check


class Start(Input):
    session: str = Field(pattern=r"^[a-f0-9]{32}$")
    rules: pf.Rules


def create(req):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        check(not conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone(),
              "Paper trading locked after emergency halt",409)
        at = providers.now()
        store.expire(conn, at)
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (req.session,)).fetchone()
        check(session and session["state"]=="RUNNING" and session["venue"] in ("NSE","BSE"),
              "Attach to an active Indian recording",409)
        start, end = calendar.bounds(session["venue"], datetime.fromtimestamp(at/1000, IST).date())
        end_ms = int(end.timestamp()*1000)
        check(at < end_ms - (req.rules.window+3)*60000,"Insufficient market time")
        check(all(f.pattern!="SMT" for f in req.rules.structure),
              "Cash SMT needs synchronized historical sessions",409)
        pf.tariff(req.rules,session["venue"],at)
        settings = canonical(req.rules.model_dump())
        old = conn.execute("SELECT id FROM desk_forward WHERE session=? AND config=?", (req.session,settings)).fetchone()
        if old:
            return {"id": old[0]}
        check(conn.execute("SELECT count(*) FROM desk_forward WHERE status IN ('RUNNING','EXITING')").fetchone()[0]<6,
              "Six active forward accounts maximum",409)
        key = uuid4().hex
        state = dict(venue=session["venue"], book=pf.new(req.rules), lanes={}, ignored=0,
                     start=max((at//60000+1)*60000,int(start.timestamp()*1000)), end=end_ms)
        conn.execute("INSERT INTO desk_forward VALUES(?,?,?,?,?,?,?,?)",
                     (key,req.session,settings,canonical(state),session["observations"],at,"RUNNING",at))
    return {"id": key}


def apply(state, r, q):
    name = q["symbol"]
    book, venue = state["book"], state["venue"]
    lane = state["lanes"].setdefault(name, {"bars":[]})
    ms = q["observed"]
    if ms >= state["end"] or q["quality"] != "OBSERVED" or not q["last"]:
        state["ignored"] += 1
        lane["gap"] = True
        lane.pop("pending",None)
        return
    if ms < state["start"]:
        lane["volume"] = q["volume"]
        return
    if ms >= state["end"]-60000:
        book["halted"] = True
    def depth(side):
        if not r.depth:
            return None
        return q["sell_qty" if side==1 else "buy_qty"] or 0

    if name in book["positions"]:
        pos = book["positions"][name]
        px = q["bid"] if pos["side"]==1 else q["ask"]
        if ms > pos["opened"] and ms > state.get("halt_after",0):
            pf.manage(book,r,venue,name,[ms,px,px,px,px,0],force=book["halted"],capacity=depth(-pos["side"]))
    pending = lane.get("pending")
    if pending and ms > pending["after"] and q["received"] > pending["after"]:
        if ms < pending["until"] and not book["halted"]:
            direction = pending["side"]
            pf.enter(book,r,venue,name,direction,q["ask"] if direction==1 else q["bid"],ms,capacity=depth(direction))
        lane.pop("pending")
    before = lane.get("bar")
    closed = tape.aggregate(lane,q,venue)
    if lane.pop("gap",False) or (before and ms//60000 > before[0]//60000+1):
        lane["bars"] = []
        lane.pop("pending",None)
        lane["incomplete"] = True
        return
    if closed and not book["halted"] and name not in book["used"]:
        if lane.pop("incomplete",False):
            return
        lane["bars"].append(closed)
        direction = pf.signal(r,lane["bars"])
        if direction:
            # At least one subsequent individually received quote is required.
            lane["pending"] = dict(side=direction,after=max(q["received"],providers.now()),
                                   until=closed[0]+120000)


def step(key):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        run = conn.execute("SELECT * FROM desk_forward WHERE id=?", (key,)).fetchone()
        if not run or run["status"] not in ("RUNNING","EXITING"):
            return
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (run["session"],)).fetchone()
        rows = conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q
            LEFT JOIN desk_book b ON b.session=q.session AND b.seq=q.seq
            WHERE q.session=? AND q.seq>? ORDER BY q.seq LIMIT 2000""",
                            (run["session"],run["cursor"])).fetchall()
    state = json.loads(run["state"])
    r = pf.Rules.model_validate_json(run["config"])
    cursor = run["cursor"]
    for q in rows:
        check(q["seq"]==cursor+1, "Discontinuous recording",409)
        apply(state,r,q)
        cursor += 1
    status = run["status"]
    at = providers.now()
    book = state["book"]
    if cursor == session["observations"] and (session["state"]!="RUNNING" or
            at-session["heartbeat"]>45000 or at >= state["end"]):
        status = "UNPRICED" if book["positions"] else "COMPLETE"
    elif book["halted"]:
        status = "EXITING" if book["positions"] else "HALTED"
    if cursor == run["cursor"] and status == run["status"]:
        return
    with db.transaction() as conn:
        conn.execute("""UPDATE desk_forward SET cursor=?,state=?,status=?,updated=?
          WHERE id=? AND cursor=? AND status=? AND updated=?""",
          (cursor,canonical(state),status,at,key,run["cursor"],run["status"],run["updated"]))


def halt(key):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM desk_forward WHERE id=?", (key,)).fetchone()
        check(row, "Unknown paper account",404)
        if row["status"] == "RUNNING":
            state = json.loads(row["state"])
            state["book"]["halted"] = True
            state["halt_after"] = providers.now()
            conn.execute("UPDATE desk_forward SET state=?,status='EXITING',updated=? WHERE id=?",
                         (canonical(state),state["halt_after"],key))
    return {"id":key}


def accounts():
    result = []
    for row in db.rows("SELECT * FROM desk_forward ORDER BY status IN ('RUNNING','EXITING') DESC, created DESC LIMIT 30"):
        state = json.loads(row.pop("state"))
        book = state["book"]
        result.append(dict(row, venue=state["venue"], summary=pf.metrics(book),ignored=state["ignored"],
                           fills=book["fills"], positions=book["positions"], rules=json.loads(row.pop("config"))))
    return result


async def supervise(stop):
    while not stop.is_set():
        try:
            rows = await asyncio.to_thread(db.rows,"SELECT id FROM desk_forward WHERE status IN ('RUNNING','EXITING')")
            for row in rows:
                try:
                    await asyncio.to_thread(step,row["id"])
                except Exception:
                    logging.exception("Paper forward step failed for %s",row["id"])
                    await asyncio.to_thread(fault,row["id"])
        except Exception:
            logging.exception("Unable to poll paper accounts")
        try:
            await asyncio.wait_for(stop.wait(),.75)
        except TimeoutError:
            pass


def fault(key):
    with db.transaction() as conn:
        conn.execute("UPDATE desk_forward SET status='ERROR' WHERE id=? AND status IN ('RUNNING','EXITING')",(key,))
