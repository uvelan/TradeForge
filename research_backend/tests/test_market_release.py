"""Offline release regressions. All observations and identities are fixtures."""
import json
from datetime import datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import (
    automation, calendar, forward, history, intelligence, portfolio as pf,
    providers, safety, store, structure,
)
from research_backend.app.markets.contracts import IST, Session, canonical


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "paper.db")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)


def test_public_cash_rejection(monkeypatch):
    from fastapi import FastAPI
    from research_backend.app.markets.routes import router
    app = FastAPI()
    app.include_router(router)
    for name in ("API_KEY", "ACCESS_TOKEN", "USER_ID", "DIRECT", "HANDOFF"):
        monkeypatch.setenv("TRADEFORGE_KITE_" + name, "REVIEW_ONLY" if name == "HANDOFF" else "MANUAL")
    monkeypatch.setattr(providers, "client", lambda *a: pytest.fail("outbound broker access"))
    origin = "http://127.0.0.1:4180"
    key = "a" * 32
    req = dict(venue="NSE", symbol="TEST", side="BUY", quantity=1, price="100")
    with db.transaction() as conn:
        conn.execute("INSERT INTO market_ticket VALUES(?,?,?,?,?,?)",
                     (key, "NSE", providers.identity("NSE"), canonical(dict(request=req, phrase="TEST ONLY")), 0, 1))
    for _ in range(2):
        with TestClient(app, base_url=origin, client=("127.0.0.1", 1000),
                        headers={"Origin": origin}) as client:
            def post(path, data):
                return client.post("/api/markets/" + path, json=data).status_code
            for action in ("ENTRY", "MODIFY", "CANCEL", "REDUCE", "PROTECT", "FLATTEN"):
                assert post("broker/preview", dict(req, action=action)) == 403
            permit = dict(id=key, phrase="TEST ONLY")
            assert post("broker/send", permit) == 403
            assert post("tickets/preview", req) == 403
            assert post("tickets/confirm", permit) == 409
    assert not db.rows("SELECT * FROM market_ticket_event")


RULES = pf.Rules(capital=100000, risk=50, daily_loss=150, stop=50, reward=2,
                 slots=3, slip=5, window=10, volume_pct=100)
OPEN = int(datetime(2026, 2, 2, 9, 15, tzinfo=IST).timestamp()*1000)


def account(monkeypatch, delay=90000, observed=2000, heartbeat=None, status="RUNNING"):
    now = OPEN + delay
    monkeypatch.setattr(providers, "now", lambda: now)
    book = pf.new(RULES)
    lane = dict(pending=dict(side=1, after=OPEN, until=OPEN+60000), bars=[])
    if status != "RUNNING":
        pf.enter(book, RULES, "NSE", "TEST", 1, 10000, OPEN)
        lane.pop("pending")
    state = dict(venue="NSE", book=book, lanes={"TEST":lane}, start=OPEN,
                 end=OPEN+375*60000, ignored=0)
    with db.transaction() as conn:
        conn.execute("""INSERT INTO market_capture
            (id,venue,provider,symbols,started,deadline,heartbeat,state,observations)
            VALUES(?,?,?,?,?,?,?,'RUNNING',1)""",
            ("a"*32,"NSE","KITE",'["TEST"]',OPEN,OPEN+600000,heartbeat or now))
        conn.execute("INSERT INTO desk_forward VALUES(?,?,?,?,?,?,?,?)",
                     ("acct","a"*32,canonical(RULES.model_dump()),canonical(state),0,OPEN,status,OPEN))
        conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                     ("a"*32,1,"TEST",OPEN+observed,OPEN+observed,9999,10001,10000,50,"OBSERVED"))


@pytest.mark.parametrize("delay,observed,expected", [
    (90000,2000,0), (59999,59999,1), (60000,59999,0), (60001,59999,0),
    (2000,0,0), (2000,3000,0), (12001,2000,0),
])
def test_evaluation_clock(monkeypatch, delay, observed, expected):
    account(monkeypatch,delay,observed)
    forward.step("acct")
    forward.step("acct")
    state = json.loads(db.one("SELECT state FROM desk_forward")["state"])
    assert len(state["book"]["fills"]) == expected
    assert len(state["book"]["positions"]) == expected


def test_expired_recorder(monkeypatch):
    account(monkeypatch,50000,49999,heartbeat=OPEN)
    forward.step("acct")
    assert not forward.accounts()[0]["fills"]


@pytest.mark.parametrize("status", ["UNPRICED","ERROR","INTERRUPTED","COMPLETE"])
def test_unresolved(monkeypatch,status):
    account(monkeypatch,status=status)
    safety.emergency()
    with db.transaction() as conn:
        store.install(conn)
    with pytest.raises(HTTPException) as exc:
        safety.reset()
    assert exc.value.status_code == 409 and "acct" in str(exc.value.detail)
    assert db.one("SELECT * FROM desk_policy WHERE key='paper_stop'")


def test_aligned():
    bars = [[OPEN+i*60000,100,101,99,100,4] for i in range(2,10)]
    assert not structure.aggregate(bars,5,5,1)
    assert structure.aggregate(bars,8,5,1)[0][0] == OPEN+5*60000


def test_disputed():
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    end=OPEN+375*60000
    bars=[[ms,100,101,99,100,4] for ms in range(OPEN,end,60000)]
    a=history.publish(spec,"UPSTOX","TRADE","NSE_EQ|INE002A01018",bars[:1],end)
    bars[0][-1]=8
    b=history.publish(spec,"KITE","TRADE","M1",bars,end)
    with pytest.raises(HTTPException) as exc:
        pf.load_sessions(pf.Run(ids=[b["id"]],rules=RULES))
    assert exc.value.status_code==409
    for key in (a["id"],b["id"]):
        with pytest.raises(HTTPException):
            history.export(key)


def test_financial_eviction(monkeypatch):
    monkeypatch.setattr(providers,"now",lambda:OPEN)
    values=dict(fcf=1,market_cap=10,ev=12,ebitda=3,debt=5,cash=2,roic1=10,roic2=12,roic3=14)
    facts=[intelligence.Fact(venue="NSE",symbol=s,kind="FINANCIAL",title="results",
            sector="IT",source="https://example.org",published="2025-01-01T10:00:00+05:30",
            values=dict(values,ev=v)) for s,v in (("TEST",12),("PEER",18))]
    intelligence.ingest(intelligence.Batch(items=facts))
    with db.transaction() as conn:
        conn.executemany("INSERT INTO desk_fact VALUES(?,?,?,?,?,?,?)",
            ((str(i),"NSE","TEST","NEWS",OPEN,'{"kind":"NEWS","symbol":"TEST"}',OPEN) for i in range(20001)))
    row=intelligence.enrich([dict(symbol="TEST")],"NSE",OPEN)[0]
    assert row["news"]==20001 and row["roic"]==12 and row["peer_median"]==6


def test_holiday():
    spec=automation.Schedule(venue="NSE",enabled=True)
    assert automation.due(spec,datetime(2026,12,25,8,45,tzinfo=IST)) == []
    calendar.save(calendar.Override(venue="NSE",day="2026-12-26",closed=False,
                                   start="10:00",end="12:00",reference="special notice"))
    assert automation.due(spec,datetime(2026,12,26,9,30,tzinfo=IST)) == ["PREMARKET"]


def test_concurrent_workers_and_ledger(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    account(monkeypatch,3000,2000)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(forward.step,["acct"]*8))
    assert len(forward.accounts()[0]["fills"])==1
    assert db.rows("SELECT evaluated,reason FROM paper_evaluation")==[dict(evaluated=OPEN+3000,reason="ELIGIBLE")]
    safety.emergency()
    forward.step("acct")
    with pytest.raises(HTTPException):
        safety.reset()


def test_concurrent_schedule_claim():
    from concurrent.futures import ThreadPoolExecutor
    spec=automation.Schedule(venue="NSE",enabled=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(bool(x) for x in pool.map(lambda _:automation.claim(spec,"2026-02-02","PREMARKET"),range(8)))==1
    assert not automation.due(spec,datetime(2028,2,2,8,45,tzinfo=IST))


def test_reopen_dispute(monkeypatch):
    from research_backend.app.markets import desk
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    def publish(volume):
        return history.publish(spec,"KITE","TRADE","M1",[[OPEN,100,100,100,100,volume]],OPEN+60000)
    first=publish(1)
    second=publish(2)
    desk.resolve_revision(desk.SelectionReview(selected=second["id"],reviewer="fixture",rationale="Checked exchange evidence"))
    assert history.read(second["id"])["bars"][0][-1]==2
    with pytest.raises(HTTPException):
        history.read(first["id"])
    publish(2)
    assert history.read(second["id"])
    publish(3)
    with pytest.raises(HTTPException):
        history.read(second["id"])
    assert len(db.rows("SELECT * FROM cash_resolution"))==1


def test_queue_persists_and_cancels():
    from research_backend.app.markets import acquisition, imports
    dates=dict(start="2021-01-01",end="2023-02-01")
    req=acquisition.Request(kind="FX",fx=imports.FXRange(symbol="EURUSD",**dates),**dates)
    job=acquisition.enqueue(req)["job"]
    assert acquisition.enqueue(req)["counts"]==[dict(status="QUEUED",n=762)]
    assert acquisition.claim()["page"]==0
    acquisition.control(job,"cancel")
    assert acquisition.claim() is None
    acquisition.control(job,"resume")
    assert acquisition.claim()["page"]==0


@pytest.mark.parametrize("minutes",[1,3,5,10,15,30,60])
def test_special_open_and_gap(minutes):
    opening=OPEN+45*60000
    bars=[[opening+i*60000,100,101,99,100,4] for i in range(2*minutes)]
    assert len(structure.aggregate(bars,len(bars),minutes,2,opening))==2
    bars[1][0]=opening
    assert not structure.aggregate(bars,len(bars),minutes,2,opening)


def test_bounded_expression():
    node=dict(pattern="BREAK",minutes=5)
    for _ in range(4):
        node=dict(op="OR",children=[node])
    valid=pf.Rules.model_validate(RULES.model_dump()|dict(expression=node))
    assert len(valid.gates())==1
    with pytest.raises(ValueError):
        pf.Rules.model_validate(RULES.model_dump()|dict(expression=dict(op="AND",children=[node])))


def test_settled_flat_and_corrupt_lock(monkeypatch):
    account(monkeypatch,delay=3000,observed=2000)
    safety.emergency()
    forward.step("acct")
    assert not safety.reset()["locked"]
    with db.transaction() as conn:
        conn.execute("UPDATE desk_forward SET state='{'")
    safety.emergency()
    assert safety.lock_status()["blockers"]["acct"]
    with pytest.raises(HTTPException):
        safety.reset()
