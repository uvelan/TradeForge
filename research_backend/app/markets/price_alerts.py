"""One-shot price thresholds scoped to a single local recording."""
from datetime import datetime
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter
from pydantic import Field

from .. import db
from ..indicator_coverage import MarketSchedule, open_intervals
from . import calendar, providers
from .contracts import IST, Input, Instrument, check, digest, units

router = APIRouter(prefix="/alerts")
ACTIVE = ("ARMED", "PAUSED")


def running(session, now):
    return (session and session["state"] == "RUNNING" and session["started"] <= now < session["deadline"]
            and 0 <= now-session["heartbeat"] <= 45000)


def window(conn, session, now):
    """Check the receipt and the observation against the same trading interval."""
    if not running(session, now) or not conn.execute(
            "SELECT 1 FROM desk_alert WHERE session=? AND status='ARMED' LIMIT 1", (session["id"],)).fetchone():
        return None
    venue = session["venue"]
    if venue == "FX":
        start = now//1000-10
        intervals = open_intervals(start, now//1000+1, MarketSchedule(kind="forex_weekly"))
        return next(((a*1000,b*1000) for a,b in intervals if a*1000 <= now < b*1000), None)
    from .archive_coverage import _calendar
    day = datetime.fromtimestamp(now/1000, IST).date()
    schedule = _calendar(conn, venue, [day])[day]
    if not schedule or schedule.closed:
        return None
    return next(((a,b) for a,b in calendar.schedule_segments(schedule,day) if a <= now < b), None)


class Alert(Input):
    session: str = Field(pattern="^[a-f0-9]{32}$")
    symbol: str
    edge: str = Field(pattern="^(ABOVE|BELOW)$")
    price: str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,5})?$")


class Edit(Alert):
    revision: str = Field(pattern="^[a-f0-9]{64}$")


def _session(conn, key):
    return conn.execute("SELECT * FROM market_capture WHERE id=?", (key,)).fetchone()


def _level(conn, session, item, now, key):
    check(running(session,now) and item.symbol in json.loads(session["symbols"]),
          "Choose an instrument in a running recording",409)
    level = units(item.price,Instrument(venue=session["venue"],symbol=item.symbol).scale)
    check(not conn.execute("""SELECT 1 FROM desk_alert WHERE session=? AND symbol=? AND edge=? AND level=?
                              AND status IN ('ARMED','PAUSED') AND id<>?""",
                           (item.session,item.symbol,item.edge,level,key)).fetchone(),
          "This threshold is already armed or paused",409)
    return level


@router.post("")
def add_alert(item: Alert):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now, key = providers.now(), uuid4().hex
        session = _session(conn,item.session)
        level = _level(conn,session,item,now,key)
        check(conn.execute("SELECT count(*) FROM desk_alert WHERE session=? AND status IN ('ARMED','PAUSED')",
                           (item.session,)).fetchone()[0]<100, "Active alert limit reached")
        conn.execute("INSERT INTO desk_alert VALUES(?,?,?,?,?,?,?,'ARMED',NULL,NULL,NULL)",
                     (key,item.session,item.symbol,item.edge,level,session["observations"],now))
    return {"id":key}


@router.get("")
def alerts(session: str):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        active = running(_session(conn,session),providers.now())
        results = []
        # Completing newer rules must never hide an unacknowledged trigger.
        pending = conn.execute("""SELECT * FROM desk_alert WHERE session=?
                AND status IN ('ARMED','PAUSED','FIRED')
                ORDER BY status='FIRED', coalesce(observed,created) DESC, id DESC""", (session,))
        history = conn.execute("""SELECT * FROM desk_alert WHERE session=?
                AND status NOT IN ('ARMED','PAUSED','FIRED','DELETED')
                ORDER BY coalesce(observed,created) DESC, id DESC LIMIT 200""", (session,))
        for item in (*pending, *history):
            row = dict(item)
            if row["status"] in ACTIVE and not active:
                row["status"] = "EXPIRED"
            results.append(dict(row,revision=digest(row)))
        return results


def _rule(conn, key):
    row = conn.execute("SELECT * FROM desk_alert WHERE id=? AND status!='DELETED'", (key,)).fetchone()
    check(row,"Unknown price alert",404)
    return row


@router.post("/{key}/edit")
def edit(key: str, item: Edit):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _rule(conn,key)
        check(item.session==row["session"] and item.symbol==row["symbol"] and row["status"] in ACTIVE
              and item.revision==digest(dict(row)), "The alert changed. Reopen it before saving.",409)
        now = providers.now()
        session = _session(conn,item.session)
        level = _level(conn,session,item,now,key)
        conn.execute("UPDATE desk_alert SET edge=?,level=?,created=?,after_seq=? WHERE id=?",
                     (item.edge,level,now,session["observations"],key))
    return {"id":key}


@router.post("/{key}/{action}")
def transition(key: str, action: Literal["pause","resume","cancel","acknowledge","delete"]):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _rule(conn,key)
        session = _session(conn,row["session"])
        now = providers.now()
        old = row["status"]
        if old in ACTIVE and not running(session,now):
            old = "EXPIRED"
        allowed,target = {
            "pause":(("ARMED",),"PAUSED"),
            "resume":(("PAUSED",),"ARMED"),
            "cancel":(ACTIVE,"CANCELLED"),
            "acknowledge":(("FIRED",),"ACKNOWLEDGED"),
            "delete":(("EXPIRED","CANCELLED","ACKNOWLEDGED"),"DELETED"),
        }[action]
        check(old in allowed,"The alert changed. Refresh the recording and try again.",409)
        if action=="resume":
            conn.execute("UPDATE desk_alert SET status=?,created=?,after_seq=? WHERE id=?",
                         (target,now,session["observations"],key))
        else:
            conn.execute("UPDATE desk_alert SET status=? WHERE id=?",(target,key))
    return {"id":key,"status":target}
