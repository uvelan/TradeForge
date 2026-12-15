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
        check(all(f.comparison in json.loads(session["symbols"]) for f in req.rules.gates()
                  if f.pattern=="SMT"),"SMT requires a peer in this same recording",409)
        pf.tariff(req.rules,session["venue"],at)
        settings = canonical(req.rules.model_dump())
        old = conn.execute("SELECT id FROM desk_forward WHERE session=? AND config=?", (req.session,settings)).fetchone()
        if old:
            return {"id": old[0]}
        check(conn.execute("SELECT count(*) FROM desk_forward WHERE status IN ('RUNNING','EXITING')").fetchone()[0]<6,
              "Six active forward accounts maximum",409)
        key = uuid4().hex
        state = dict(venue=session["venue"], book=pf.new(req.rules), lanes={}, ignored=0,
                     opening=int(start.timestamp()*1000), version=3, start=max((at//60000+1)*60000,int(start.timestamp()*1000)), end=end_ms)
        conn.execute("INSERT INTO desk_forward VALUES(?,?,?,?,?,?,?,?)",
                     (key,req.session,settings,canonical(state),session["observations"],at,"RUNNING",at))
    return {"id": key}


def eligibility(state, lane, q, at, session):
    observed, received = q["observed"], q["received"]
    if (session["state"] != "RUNNING" or not 0 <= at-session["heartbeat"] <= 45000
            or at >= min(session["deadline"], state["end"]) or observed < session["started"]):
        return "INACTIVE"
    if q["quality"] != "OBSERVED" or not q["last"] or not 0 < (q["bid"] or 0) <= (q["ask"] or 0):
        return "NO_BOOK"
    if not observed <= received <= at or at-observed > 10000:
        return "CLOCK"
    if observed <= lane.get("last_observed", -1) or received < lane.get("last_received", -1):
        return "REORDERED"
    return "ELIGIBLE"


def apply(state, r, q, at, session):
    """All clocks are epoch milliseconds. Replay supplies the recorded evaluation instant."""

    name = q["symbol"]
    book, venue = state["book"], state["venue"]
    lane = state["lanes"].setdefault(name, {"bars":[]})
    ms = q["observed"]
    reason = eligibility(state, lane, q, at, session)
    pending = lane.get("pending")
    if pending and at >= pending["until"]:
        lane.pop("pending")
        if reason == "ELIGIBLE":
            reason = "EXPIRED"
    if reason not in ("ELIGIBLE", "EXPIRED"):
        state["ignored"] += 1
        lane.update(gap=True, volume=None)
        lane.pop("pending",None)
        return reason
    lane.update(last_observed=ms, last_received=q["received"])
    if ms < state["start"]:
        lane["volume"] = q["volume"]
        return "WARMUP"
    if at >= state["end"]-60000:
        book["halted"] = True
    if lane.get("bar") and ms//60000 > lane["bar"][0]//60000+1:
        lane["gap"] = True
        lane.pop("pending",None)
    def depth(side):
        if not r.depth:
            return None
        return max(0,(q["sell_qty" if side==1 else "buy_qty"] or 0)-r.queue_ahead)

    if name in book["positions"]:
        pos = book["positions"][name]
        px = q["bid"] if pos["side"]==1 else q["ask"]
        if ms > pos["opened"] and ms > state.get("halt_after",0):
            pf.manage(book,r,venue,name,[ms,px,px,px,px,0],force=book["halted"],capacity=depth(-pos["side"]))
    pending = lane.get("pending")
    if pending and ms >= pending["after"]+r.latency_ms and ms > pending["after"] and q["received"] > pending["after"]:
        if at < pending["until"] and not book["halted"]:
            direction = pending["side"]
            pf.enter(book,r,venue,name,direction,q["ask"] if direction==1 else q["bid"],ms,capacity=depth(direction))
        lane.pop("pending")
    before = lane.get("bar")
    closed = tape.aggregate(lane,q,venue)
    if lane.pop("gap",False) or (before and ms//60000 > before[0]//60000+1):
        lane["bars"] = []
        lane.pop("pending",None)
        lane["incomplete"] = True
        return "GAP"
    if closed and not book["halted"] and name not in book["used"]:
        if lane.pop("incomplete",False):
            return "PARTIAL"
        lane["bars"].append(closed)
        evaluate(state,r,at)

    return reason


def evaluate(state,r,at):
    # Either side may finish first. Never read beyond the common completed bar.
    comparisons={g.comparison for g in r.gates() if g.pattern=="SMT"}
    lanes=state["lanes"]
    for name,lane in lanes.items():
        bars=lane["bars"]
        if not bars or name in state["book"]["used"] or lane.get("gap"):
            continue
        last=bars[-1][0]
        if last<=lane.get("evaluated",-1):
            continue
        if at>=last+120000 or any(peer==name or not lanes.get(peer,{}).get("bars")
                or lanes[peer].get("gap") or lanes[peer]["bars"][-1][0]!=last for peer in comparisons):
            lane["result"]="INSUFFICIENT_DATA"
            continue
        peers={peer:lanes[peer]["bars"] for peer in comparisons}
        direction=pf.signal(r,bars,None,peers,name,state.get("opening",state["end"]-375*60000))
        lane.update(evaluated=last,result="SIGNAL" if direction else "NO_SIGNAL")
        if direction:
            lane["pending"]=dict(side=direction,after=at,until=last+120000)


def step(key, clock=None):
    # Lock before loading risk, lease and cursor. A halt or another worker cannot
    # interleave a stale decision with its ledger entry.
    clock = clock or providers.now
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = conn.execute("SELECT * FROM desk_forward WHERE id=?", (key,)).fetchone()
        if not run or run["status"] not in ("RUNNING","EXITING"):
            return
        state = json.loads(run["state"])
        session_id = state.get("exit_session", run["session"])
        session = conn.execute("SELECT * FROM market_capture WHERE id=?", (session_id,)).fetchone()
        rows = conn.execute("""SELECT q.*,b.buy_qty,b.sell_qty FROM market_quote q
            LEFT JOIN desk_book b ON b.session=q.session AND b.seq=q.seq
            WHERE q.session=? AND q.seq>? ORDER BY q.seq LIMIT 256""",
                            (session_id,run["cursor"])).fetchall()
        r = pf.Rules.model_validate_json(run["config"])
        cursor = run["cursor"]
        book = state["book"]
        if conn.execute("SELECT 1 FROM desk_policy WHERE key='paper_stop'").fetchone():
            book["halted"] = True
        for q in rows:
            check(q["seq"]==cursor+1, "Discontinuous recording",409)
            at = clock()
            reason = apply(state,r,q,at,session)
            cursor += 1
            conn.execute("INSERT INTO paper_evaluation VALUES(?,?,?,?,?)",
                         (key,session_id,cursor,at,reason))
        status = run["status"]
        at = clock()
        changed = False
        if (session["state"]!="RUNNING" or not 0 <= at-session["heartbeat"] <= 45000
                or at >= min(session["deadline"],state["end"])):
            status = "UNPRICED" if book["positions"] else "COMPLETE"
        elif book["halted"]:
            status = "EXITING" if book["positions"] else "HALTED"
        for lane in state["lanes"].values():
            if "pending" in lane and (status!="RUNNING" or at>=lane["pending"]["until"]):
                lane.pop("pending")
                changed = True
        if cursor != run["cursor"] or status != run["status"] or changed:
            conn.execute("UPDATE desk_forward SET cursor=?,state=?,status=?,updated=? WHERE id=?",
                         (cursor,canonical(state),status,at,key))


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
                           decisions={s:l.get("result","WARMUP") for s,l in state["lanes"].items()},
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
