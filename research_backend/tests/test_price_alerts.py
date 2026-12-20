"""Isolated capture and price alert tests. No broker, live orders or outbound messages."""
from datetime import datetime
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db
from research_backend.app.markets import calendar, capture, price_alerts, providers, routes

BASE = "/api/markets/alerts"
KEY = "a"*32
START = int(datetime.fromisoformat("2026-02-04T05:20:00Z").timestamp()*1000)


@pytest.fixture
def clock(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"alerts.sqlite")
    db.initialize()
    now = [START]
    monkeypatch.setattr(providers,"now",lambda:now[0])
    return now


def arm(venue="FX",symbol="EURUSD",edge="ABOVE",price="1.10000"):
    with db.transaction() as conn:
        conn.execute("""INSERT INTO market_capture
          (id,venue,provider,symbols,started,deadline,heartbeat,state)
          VALUES(?,?,?,?,?,?,?,'RUNNING')""",
          (KEY,venue,"TEST",json.dumps([symbol]),START,START+60000,START))
    return price_alerts.add_alert(price_alerts.Alert(session=KEY,symbol=symbol,edge=edge,price=price))["id"]


def quote(observed=1,received=1,quality="OBSERVED",symbol="EURUSD",bid=110000,last=None):
    return dict(symbol=symbol,observed=START+observed,received=START+received,
                quality=quality,bid=bid,ask=bid+1,last=last,volume=1)


def current():
    row, = price_alerts.alerts(KEY)
    return row


@pytest.mark.parametrize("observed,received,stamp,quality", [
    (-1,1,1,"OBSERVED"),(0,1,1,"OBSERVED"),(1,1,10002,"OBSERVED"),
    (1,2,1,"OBSERVED"),(2,1,2,"OBSERVED"),(1,1,1,"UNAVAILABLE"),
    (1,1,1,"INTERRUPTED"),(1,1,1,"STALE"),
])
def test_reject_ineligible_receipt(clock,observed,received,stamp,quality):
    arm()
    clock[0]+=stamp
    assert capture.append(KEY,[quote(observed,received,quality)])
    assert current()["status"]=="ARMED"


def test_one_shot_and_scope(clock):
    key = arm()
    clock[0]+=3
    capture.append(KEY,[quote(symbol="GBPUSD"),quote(2,2,bid=109999),quote()])
    assert current()["status"]=="ARMED"
    capture.append(KEY,[quote(3,3)])
    event = current()
    assert event["status"]=="FIRED" and event["price"]==110000
    clock[0]+=5
    capture.append(KEY,[quote(8,8,bid=110001)])
    assert current()==event
    assert price_alerts.transition(key,"acknowledge")["status"]=="ACKNOWLEDGED"
    assert price_alerts.transition(key,"delete")["status"]=="DELETED"
    assert not price_alerts.alerts(KEY)


def test_pending_reviews_are_never_displaced_by_completed_history(clock):
    key = arm()
    clock[0] += 3
    capture.append(KEY, [quote()])
    with db.transaction() as conn:
        for i in range(201):
            conn.execute("""INSERT INTO desk_alert VALUES(?,?,?,?,?,?,?,'CANCELLED',NULL,NULL,NULL)""",
                         (f"{i:032x}", KEY, "EURUSD", "ABOVE", 110001, 1, START+4+i))
    rows = price_alerts.alerts(KEY)
    assert [r["id"] for r in rows if r["status"] == "FIRED"] == [key]
    assert sum(r["status"] == "CANCELLED" for r in rows) == 200


@pytest.mark.parametrize("elapsed,state", [(45001,"RUNNING"),(60000,"RUNNING"),(1,"STOPPED")])
def test_expired_recordings(clock,elapsed,state):
    key = arm()
    with db.transaction() as conn:
        conn.execute("UPDATE market_capture SET state=? WHERE id=?",(state,KEY))
    clock[0]+=elapsed
    assert current()["status"]=="EXPIRED"
    assert price_alerts.transition(key,"delete")["status"]=="DELETED"


def test_pause_edit_resume_delete_and_stale_write(clock):
    key = arm()
    app = FastAPI()
    app.include_router(routes.router)
    api = TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",1000),
                     headers={"origin":"http://127.0.0.1:4180"})
    def send(action,body=None):
        return api.post(f"{BASE}/{key}/{action}",json=body or {})
    body = dict(session=KEY,symbol="EURUSD",edge="ABOVE",price="1.10")
    assert api.post(BASE,json=body).status_code==409
    assert api.post(BASE,json=dict(body,symbol="GBPUSD")).status_code==409
    item = dict(body,revision=current()["revision"],edge="BELOW")
    assert send("pause").status_code==200
    assert send("edit",item).status_code==409
    item.update(revision=current()["revision"])
    assert send("edit",item).status_code==200
    assert current()["status"]=="PAUSED" and current()["edge"]=="BELOW"
    clock[0]+=3
    capture.append(KEY,[quote()])
    assert send("resume").status_code==200
    capture.append(KEY,[quote(2,3)])
    assert current()["status"]=="ARMED"
    clock[0]+=1
    capture.append(KEY,[quote(4,4)])
    assert current()["status"]=="FIRED"
    assert send("delete").status_code==409
    assert send("acknowledge").status_code==200
    assert send("delete").status_code==200
    assert api.get(BASE,params={"session":KEY}).json()==[]


@pytest.mark.parametrize("venue", ["NSE","BSE"])
def test_cash_uses_last_and_respects_exchange_closure(clock,venue):
    arm(venue,"TCS","BELOW","100")
    def configure(closed):
        calendar.save(calendar.Override(venue=venue,day="2026-02-04",closed=closed,reference="test calendar"))
    configure(True)
    clock[0]+=1
    capture.append(KEY,[quote(symbol="TCS",last=10000)])
    assert current()["status"]=="ARMED"
    configure(False)
    clock[0]+=1
    capture.append(KEY,[quote(2,2,symbol="TCS",last=10001,bid=9900)])
    assert current()["status"]=="ARMED"
    clock[0]+=1
    capture.append(KEY,[quote(3,3,symbol="TCS",last=10000,bid=9990)])
    assert current()["status"]=="FIRED" and current()["price"]==10000


def test_unknown_bse_schedule_does_not_authorize_thresholds(clock):
    arm("BSE","TCS","BELOW","100")
    clock[0]+=1
    capture.append(KEY,[quote(symbol="TCS",last=10000)])
    assert current()["status"]=="ARMED"


def test_cancel_and_rearm(clock):
    key = arm()
    price_alerts.transition(key,"cancel")
    assert current()["status"]=="CANCELLED"
    price_alerts.transition(key,"delete")
    other = price_alerts.add_alert(price_alerts.Alert(session=KEY,symbol="EURUSD",edge="ABOVE",price="1.1"))
    assert current()["id"]==other["id"]!=key


def test_weekend_threshold_is_suppressed(clock):
    arm()
    clock[0]+=3*86400000
    now = clock[0]
    with db.transaction() as conn:
        conn.execute("UPDATE market_capture SET started=?,deadline=?,heartbeat=? WHERE id=?",
                     (now-10,now+60000,now,KEY))
    capture.append(KEY,[quote(now-START,now-START)])
    assert current()["status"]=="ARMED"
