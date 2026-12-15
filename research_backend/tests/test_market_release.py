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


@pytest.mark.parametrize("total",[19999,20000,20001,25000])
def test_financial_eviction(monkeypatch,total):
    monkeypatch.setattr(providers,"now",lambda:OPEN)
    values=dict(fcf=1,market_cap=10,ev=12,ebitda=3,debt=5,cash=2,roic1=10,roic2=12,roic3=14)
    facts=[intelligence.Fact(venue="NSE",symbol=s,kind="FINANCIAL",title="results",
            sector="IT",source="https://example.org",published="2025-01-01T10:00:00+05:30",
            values=dict(values,ev=v)) for s,v in (("TEST",12),("PEER",18))]
    intelligence.ingest(intelligence.Batch(items=facts))
    with db.transaction() as conn:
        conn.executemany("INSERT INTO desk_fact VALUES(?,?,?,?,?,?,?)",
            ((str(i),"NSE","TEST","NEWS",OPEN,'{"kind":"NEWS","symbol":"TEST"}',OPEN) for i in range(total)))
    row=intelligence.enrich([dict(symbol="TEST")],"NSE",OPEN)[0]
    plan=db.rows("""EXPLAIN QUERY PLAN SELECT id FROM desk_fact WHERE venue=? AND kind=? AND symbol=?
          AND known<=? AND received<=? ORDER BY known DESC,received DESC,id DESC LIMIT 1""",
          ("NSE","FINANCIAL","TEST",OPEN,OPEN))
    print(total,[p["detail"] for p in plan])
    assert any("desk_fact_rank" in p["detail"] for p in plan)
    assert row["news"]==total and row["roic"]==12 and row["peer_median"]==6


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


@pytest.mark.parametrize("delay,expected",[(3000,1),(90000,0)])
def test_replay_uses_worker_time(monkeypatch,delay,expected):
    account(monkeypatch,delay=delay)
    forward.step("acct")
    monkeypatch.setattr(providers,"now",lambda:pytest.fail("wall clock during replay"))
    replay=forward.replay("acct","a"*32,1)
    assert len(replay["book"]["fills"])==expected
    with pytest.raises(HTTPException):
        forward.replay("acct","a"*32,2)


def test_public_bse_reference():
    from research_backend.app.markets import imports
    # Selected fields from BSE CM 2025-11-13, full file SHA-256
    # 35522dc41ee5061955b5519c78150f096ce96cf0d12897224f95e203283b2988
    raw=(b"TradDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol\n"
         b"2025-11-13,CM,BSE,STK,500325,INE002A01018,RELIANCE,A,1512.50,1522.00,1505.60,1510.60,1511.75,1136211\n")
    req=imports.BseDay(venue="BSE",day="2025-11-13",symbol="RELIANCE",isin="INE002A01018")
    assert imports.bse_equity(req,raw)["prices_paise"]["ClsPric"]==151060
    with pytest.raises(HTTPException):
        imports.bse_equity(req.model_copy(update={"symbol":"TEST"}),raw)


def test_split_session():
    calendar.save(calendar.Override(venue="NSE",day="2026-02-02",closed=False,
        start="09:15",end="09:40",breaks=[["09:22","09:28"]],reference="fixture exchange"))
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    bars=[[OPEN+i*60000,100,101,99,100,10] for i in range(25) if i<7 or i>=13]
    day=history.publish(spec,"TEST","TRADE","test",bars,OPEN+25*60000)
    assert day["missing"]==0 and len(day["segments"])==2
    assert structure.aggregate(bars,12,5,1,day["segments"][1][0])[0][0]==OPEN+13*60000
    assert not structure.aggregate(bars,12,5,2,day["segments"][1][0])
    assert pf.backtest(pf.Run(ids=[day["id"]],rules=RULES))["days"][0]["symbols"]==["TEST"]


def test_strict_smt_waits_for_peer(monkeypatch):
    rule=structure.Structure(pattern="SMT",minutes=1,lookback=2,comparison="PEER")
    r=RULES.model_copy(update=dict(structure=[rule]))
    state=dict(book=pf.new(r),opening=OPEN,end=OPEN+375*60000,lanes={})
    state["lanes"]["TEST"]=dict(bars=[[OPEN,100,101,99,100,10]])
    forward.evaluate(state,r,OPEN+60001)
    assert state["lanes"]["TEST"]["result"]=="INSUFFICIENT_DATA"
    state["lanes"]["PEER"]=dict(bars=[[OPEN,101,102,100,100,10]])
    forward.evaluate(state,r,OPEN+60002)
    assert state["lanes"]["TEST"]["result"]=="NO_SIGNAL"


def test_screenshot_cutoff_and_sequence():
    from research_backend.app.markets import learning
    day=dict(venue="NSE",symbol="TEST",scale=100,basis="TRADE",cutoff=OPEN+300000,
             bars=[[OPEN+i*60000,100,101,99,100,10] for i in range(5)])
    claim=dict(timeframe="M1",indicators={},cutoff_ms=day["cutoff"],candles=[
        dict(venue="NSE",symbol="TEST",open_ms=b[0],open=1,high=1.01,low=.99,close=1,volume=10)
        for b in day["bars"]])
    assert learning.verify_sequence(claim,day)["status"]=="MATCHED_SEQUENCE"
    claim["candles"][2]["open_ms"]+=60000
    assert learning.verify_sequence(claim,day)["status"]=="MISMATCH"


def test_no_revised_consensus_leak(monkeypatch):
    data=dict(venue="NSE",symbol="TEST",period="FY25",currency="INR",scope="CONSOLIDATED",
              occurs="2026-02-02T09:15:00+05:30",title="EPS",source="https://example.org",
              published="2026-02-01T10:00:00+05:30")
    for now,eps in [(OPEN-1,12),(OPEN,15),(OPEN+1,20)]:
        monkeypatch.setattr(providers,"now",lambda:now)
        intelligence.ingest(intelligence.Batch(items=[intelligence.Fact(**data,kind="CONSENSUS",values=dict(eps=eps))]))
    result=intelligence.surprise(dict(data,values=dict(eps=16)))
    assert result["estimate"]==12 and result["delta"]==4
    assert intelligence.surprise(dict(data,scope="STANDALONE",values=dict(eps=16))) is None


@pytest.mark.parametrize("move,expected", [(500,"LONG"),(-500,"SHORT"),(0,"NO TRADE")])
def test_open_review(monkeypatch,move,expected):
    from research_backend.app.markets import learning
    now=OPEN+360001
    account(monkeypatch,delay=360001)
    with db.transaction() as conn:
        for i in range(1,7):
            ms=OPEN+60000*i
            px=10000+(move if i>=5 else 0)
            conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                         ("a"*32,i+1,"TEST",ms,ms,px-1,px+1,px,50+10*i+(50 if i>=5 else 0),"OBSERVED"))
        conn.execute("UPDATE market_capture SET observations=7")
    rows=[dict(symbol="TEST",status="WATCH")]
    day=datetime.fromtimestamp(now/1000,IST).date()
    learning.after_open(rows,"NSE",day,now)
    assert rows[0]["status"]==expected
    rows=[dict(symbol="TEST",status="WATCH")]
    learning.after_open(rows,"NSE",day,now+10001)
    assert rows[0]["status"]=="NO TRADE"


def test_partial_exit_does_not_reuse_depth():
    r=RULES.model_copy(update=dict(depth=True))
    book=pf.new(r)
    pf.enter(book,r,"NSE","TEST",1,10000,OPEN,capacity=5)
    state=dict(venue="NSE",book=book,lanes={},start=OPEN,end=OPEN+600000,ignored=0)
    session=dict(state="RUNNING",started=OPEN,deadline=OPEN+600000,heartbeat=OPEN)
    for i,depth in enumerate([2,2,5],1):
        at=OPEN+i*1000
        q=dict(symbol="TEST",observed=at,received=at,bid=9800,ask=9805,last=9800,volume=i,
               quality="OBSERVED",buy_qty=depth,sell_qty=depth)
        forward.apply(state,r,q,at,session)
        if i==2:
            assert book["positions"]["TEST"]["quantity"]==3
    assert not book["positions"]
    assert [f["quantity"] for f in book["fills"]]==[5,2,3]


def test_sector_reservations():
    r=RULES.model_copy(update=dict(sector_limit_bps=1000,sectors={"TEST":"IT","PEER":"IT"}))
    book=pf.new(r)
    for name in ("TEST","PEER"):
        pf.enter(book,r,"NSE",name,1,10000,OPEN)
    assert 0<sum(p["quantity"]*p["entry"] for p in book["positions"].values())<=1000000


def test_upgrade_preserves_disputed_originals():
    from research_backend.app.markets.contracts import digest
    with db.transaction() as conn:
        for provider,volume in [("KITE",100),("UPSTOX",101)]:
            day=dict(venue="NSE",symbol="TEST",day="2026-02-02",basis="TRADE",provider=provider,
                     source="fixture",currency="INR",scale=100,bars=[[OPEN,100,101,99,100,volume]])
            conn.execute("INSERT INTO market_hours VALUES(?,?,?,?,?,?,?,?,?,?)",
                (digest(day),"NSE","TEST",day["day"],provider,"TRADE",1,374,canonical(day),"fixture"))
    for _ in range(2):
        with db.transaction() as conn:
            store.install(conn)
            assert not conn.in_transaction
            assert conn.execute("SELECT count(*) FROM cash_revision WHERE blocked").fetchone()[0]==2
            assert conn.execute("SELECT count(*) FROM cash_conflict").fetchone()[0]==1
            assert conn.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
