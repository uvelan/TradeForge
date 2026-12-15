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


def test_resume_gap_honors_open_position():
    # Entry just before the break. The first reopening print crosses the stop.
    r=RULES.model_copy(update=dict(window=5))
    bars=[[OPEN+i*60000,10000,10000,10000,10000,100] for i in [0,1,2,3,4,5,6,12,13,14]]
    bars[5][2]=bars[5][4]=10100
    bars[6][1:5]=[10100]*4
    bars[7][1:5]=[9500]*4
    bars[8][1:5]=bars[9][1:5]=[10100]*4
    result=pf.simulate(pf.Run(ids=["a"*64],rules=r),"NSE",{"2026-02-02":{"TEST":bars}})
    fills=result["periods"]["development"]["fills"]
    assert fills[-1]["at"]==bars[7][0] and fills[-1]["reason"]=="STOP_GAP"


def test_smt_late_receipt_cannot_close_a_minute():
    state=dict(venue="NSE",book=pf.new(RULES),lanes={},start=OPEN,end=OPEN+600000,ignored=0)
    session=dict(state="RUNNING",started=OPEN,deadline=OPEN+600000,heartbeat=OPEN+60000)
    for observed,received in [(59999,60001),(60002,60003)]:
        q=dict(symbol="TEST",observed=OPEN+observed,received=OPEN+received,bid=10000,ask=10005,
               last=10000,volume=1,quality="OBSERVED")
        forward.apply(state,RULES,q,OPEN+received,session)
    assert not state["lanes"]["TEST"]["bars"]


def test_version_replay_and_survivorship():
    from research_backend.app.markets import validation,tape
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    bars=[[OPEN+i*60000,100,101,99,100,100] for i in range(375)]
    bars[11][2]=bars[11][4]=105
    key=history.publish(spec,"KITE","TRADE","M1",bars,OPEN+375*60000)["id"]
    version=validation.save(validation.Save(venue="NSE",name="Saved",expected=0,rules=RULES))["id"]
    assert pf.replay_signal(key,version,11,[])["status"]=="BUY"
    assert pf.replay_signal(key,version,10,[])["status"]=="NO_SIGNAL"
    pin=tape.report("MEMBERSHIP",dict(intervals={"TEST":[["2026-02-03",None,"TEST"]]}))
    with pytest.raises(HTTPException):
        pf.load_sessions(pf.Run(ids=[key],membership=pin["id"],rules=RULES))


def test_cited_action_adjustment(monkeypatch):
    from research_backend.app.markets import desk
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    key=history.publish(spec,"KITE","TRADE","M1",[[OPEN,10000,10000,10000,10000,50]],OPEN+60000)["id"]
    through=OPEN+5*86400000
    monkeypatch.setattr(providers,"now",lambda:through)
    facts=[intelligence.Fact(venue="NSE",symbol="TEST",published="2026-02-02T09:20:00+05:30",
        source="https://example.org",currency="INR",title="Fixture",kind=kind,values=values,
        occurs=f"2026-02-0{i}T09:15:00+05:30") for i,(kind,values) in enumerate([
        ("DIVIDEND",dict(cash_paise=100,prior_close_paise=10000)),
        ("RIGHTS",dict(old=4,offered=1,price_paise=5000,prior_close_paise=10000))],3)]
    intelligence.ingest(intelligence.Batch(items=facts))
    assert desk.adjusted(key,through,True)["bars"][0][4:]==[8910,50]
    assert history.read(key)["bars"][0][4:]==[10000,50]


def test_stranded_close_then_journal(monkeypatch):
    from research_backend.app.markets import learning
    from research_backend.app import domain
    account(monkeypatch,status="UNPRICED")
    safety.emergency()
    session="a"*32
    req=safety.Resolution(account="acct",reason="Verified same-venue follow-up recording",session=session)
    assert safety.resolve(req)["status"]=="EXITING"
    forward.step("acct")
    assert len(forward.accounts()[0]["positions"])==1
    now=OPEN+92000
    monkeypatch.setattr(providers,"now",lambda:now)
    with db.transaction() as conn:
        conn.execute("UPDATE market_capture SET observations=2,heartbeat=?",(now,))
        conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
            (session,2,"TEST",now-1,now,9999,10001,10000,100,"OBSERVED"))
    forward.step("acct")
    forward.step("acct")
    assert [f["reason"] for f in forward.accounts()[0]["fills"]]==["ENTRY","HALT"]
    assert safety.reset()["locked"] is False
    calls=[]
    def save(conn, entry):
        calls.append(entry)
        conn.execute("INSERT INTO journal_entries(id) VALUES('R-00001')")
        return "R-00001",None,None
    monkeypatch.setattr(domain,"insert_journal",save)
    monkeypatch.setattr(domain,"journal_materialize",lambda:None)
    assert learning.journal_forward("acct")==learning.journal_forward("acct")
    assert len(calls)==1 and db.one("SELECT * FROM paper_journal")["journal"]=="R-00001"


def test_preview_replay_api(tmp_path,monkeypatch):
    from scripts.market_preview import application
    from scripts import terminal
    # Backend-only workers have no bundled UI. Exercise both preview middleware layers.
    (tmp_path/"index.html").write_text("<html><head></head><body></body></html>")
    monkeypatch.setattr(terminal,"DIST",tmp_path)
    from research_backend.app.markets import validation
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    key=history.publish(spec,"KITE","TRADE","M1",[[OPEN,100,101,99,100,100]],OPEN+60000)["id"]
    version=validation.save(validation.Save(venue="NSE",name="Saved",expected=0,rules=RULES))["id"]
    origin="http://127.0.0.1:4196"
    with TestClient(application("public"),base_url=origin,client=("127.0.0.1",2000),headers={"Origin":origin}) as client:
        data=client.post("/research/api/markets/cash-rules/replay",json=dict(version=version,source=key,index=0))
        assert data.status_code==200 and data.json()["status"]=="INSUFFICIENT_DATA"
        for route in ("broker/send", "archive/cohort", "calendar/import", "nse/announcements",
                      "feeds/check", "cash-rules/draft", "forward/" + "a"*32 + "/audit"):
            assert client.post("/research/api/markets/" + route, json={}).status_code == 403, route


@pytest.mark.parametrize("side",["BUY","SELL"])
def test_manual_chart_entry_cancel_protect_exit(monkeypatch,side):
    account(monkeypatch,3000,2000)
    with db.transaction() as conn:
        row=conn.execute("SELECT * FROM desk_forward").fetchone()
        state=json.loads(row["state"])
        state["lanes"]["TEST"].pop("pending")
        rules=RULES.model_copy(update=dict(manual_paper=True))
        conn.execute("UPDATE desk_forward SET config=?,state=?",(canonical(rules.model_dump()),canonical(state)))
    def stage(n,action,stop=None):
        return forward.instruct("acct",forward.Instruction(session="a"*32,symbol="TEST",cursor=n,
                                                          action=action,stop_paise=stop))
    def advance(n):
        now=OPEN+n*3000
        monkeypatch.setattr(providers,"now",lambda:now)
        with db.transaction() as conn:
            conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("a"*32,n,"TEST",now-1,now,9999,10001,10000,100,"OBSERVED"))
            conn.execute("UPDATE market_capture SET observations=?,heartbeat=?",(n,now))
        forward.step("acct")
    forward.step("acct")
    assert not stage(1,side)["routing"]
    with pytest.raises(HTTPException):
        stage(1,side)
    stage(1,"CANCEL")
    assert not forward.accounts()[0]["fills"]
    stage(1,side)
    advance(2)
    with pytest.raises(HTTPException):
        stage(2,"TIGHTEN",9000 if side=="BUY" else 11000)
    stop=9980 if side=="BUY" else 10020
    stage(2,"TIGHTEN",stop)
    advance(3)
    assert forward.accounts()[0]["positions"]["TEST"]["stop"]==stop
    stage(3,"EXIT")
    advance(4)
    result=forward.replay("acct","a"*32,4)
    assert [f["reason"] for f in result["book"]["fills"]]==["ENTRY","MANUAL_EXIT"]
    assert not result["book"]["positions"]
    entry,exit_fill=result["book"]["fills"]
    assert [entry["price"],exit_fill["price"]]==([10006,9994] if side=="BUY" else [9994,10006])
    fees=sum(sum(f["fees"].values()) for f in (entry,exit_fill))
    assert result["book"]["cash"]==10_000_000-12*entry["quantity"]-fees


def test_register_api_interval_integrity():
    from fastapi import FastAPI
    from research_backend.app.markets import acquisition as ac, tape
    app=FastAPI()
    app.include_router(ac.router)
    first=dict(venue="NSE",symbol="OLD",isin="INE000A01001",start="2020-01-01",
               end="2023-01-01",source="https://example.org/rename")
    second=dict(first,symbol="NEW",start=first["end"],end="2025-01-01")
    with TestClient(app) as client:
        def register(*rows):
            return client.post("/archive/register",json=dict(listings=list(rows)))
        assert register(first,dict(second,start="2022-12-31")).status_code==422
        assert register(first,dict(second,start="2023-02-29")).status_code==422
        assert register(first,dict(second,start=0)).status_code==422
        pin=register(first,second,dict(first,venue="BSE")).json()["id"]
        assert set(ac.active(pin,"NSE","2023-01-01","2023-01-01"))=={"NEW"}
        assert not ac.active(pin,"NSE","2025-01-01","2025-01-01")
        assert not ac.active(pin,"NSE","2022-12-31","2023-01-01")
        tape.report("MEMBERSHIP",dict(intervals={"NEW":[["2023-01-01",None,"sample"]]}))
        request=dict(kind="ISSUERS",registry_id=pin,start="2023-01-01",end="2023-01-01",membership=True,annual=True)
        result=client.post("/archive/queue",json=request).json()
        assert result["counts"]==[dict(status="QUEUED",n=2)]
        assert client.post("/archive/queue",json=dict(request,end="2025-01-01")).status_code==409


def test_comparable_windows_and_news(monkeypatch):
    monkeypatch.setattr(providers,"now",lambda:OPEN)
    values=dict(fcf=1,market_cap=10,ev=12,ebitda=3,debt=5,cash=2,roic1=10,roic2=12,roic3=14)
    facts=[]
    keys={}
    for symbol,change in (("TEST",5),("ONE",2),("TWO",4),("NIFTY50",1)):
        spec=Session(venue="NSE",symbol=symbol,day="2026-02-02")
        bars=[[OPEN+i*60000,100,110,99,100+(change if i>=5 else 0),10] for i in range(10)]
        basis="INDEX" if symbol=="NIFTY50" else "TRADE"
        keys[symbol]=history.publish(spec,"TEST",basis,"fixture",bars,OPEN+600000)["id"]
        if basis=="TRADE":
            facts.append(intelligence.Fact(venue="NSE",symbol=symbol,kind="FINANCIAL",sector="IT",
                title="Results",frequency="ANNUAL",scope="STANDALONE" if symbol=="TWO" else "CONSOLIDATED",
                source="https://example.org",published="2026-01-01T10:00:00+05:30",values=values))
    intelligence.ingest(intelligence.Batch(items=facts))
    monkeypatch.setattr(providers,"now",lambda:OPEN+300000)
    news=dict(venue="NSE",symbol="TEST",kind="NEWS",title="Order announcement",
              published="2026-02-02T09:20:00+05:30")
    intelligence.ingest(intelligence.Batch(items=[
        intelligence.Fact(**news,source="https://example.org/a"),
        intelligence.Fact(**news,source="https://example.org/b"),
        intelligence.Fact(**dict(news,kind="DELIVERY"),source="https://example.org/c",
                          values=dict(delivered=5,traded=10))]))
    enriched=intelligence.enrich([dict(symbol="TEST")],"NSE",OPEN+300000)[0]
    assert (enriched["peer_count"],enriched["news"])==(1,1)
    assert intelligence.trends("NSE","TEST",OPEN+300000)[0]["observations"][0]["values"]["delivery_pct"]==50
    def inspect(index):
        return next(r for r in intelligence.events(keys["TEST"],index)["items"] if r["kind"]=="NEWS")
    assert "window" not in inspect(8)
    result=inspect(9)
    assert len(result["copies"])==1 and result["volume_ratio"]==1
    window=result["window"]
    assert window["benchmark_excess_pp"]==4 and window["sector_excess_pp"]==2
    assert window["sample"]==2 and window["standard_error_pp"]==1


@pytest.mark.parametrize("pattern",["SESSION","CHOCH","PRIOR","PSP"])
def test_new_gates_and_missing_invalidation(pattern):
    rule=structure.Structure(pattern=pattern,lookback=2,minutes=1,comparison="PEER" if pattern=="PSP" else "")
    bars=[[0,100,104,99,102,10],[60000,101,103,98,99,10],[120000,100,110,99,105,10]]
    peers={"PEER":[*bars[:2],[120000,104,105,99,100,10]]}
    assert structure.matches(rule,1,bars,3,peers,"TEST",0)
    assert not structure.matches(rule,-1,bars,3,peers,"TEST",0)
    if pattern=="PSP":
        peers["PEER"].pop()
        assert structure.matches(rule,1,bars,3,peers,"TEST",0,missing=None) is None
    data=[[OPEN+i*60000,100,101,99,100,100] for i in range(12)]
    data[-1][2]=data[-1][4]=105
    config=RULES.model_copy(update=dict(invalidation=pf.Group(op="AND",children=[rule.model_copy(update=dict(minutes=15))])))
    trace={}
    assert pf.signal(config,data,opening=OPEN,trace=trace)==0
    assert trace["reason"]=="GATE_DATA_MISSING" and trace["gates"]==[None]
    assert pf.signal(config,data,opening=OPEN,legacy=True)==1


def test_joint_stress_and_signs():
    from research_backend.app.markets import validation as v
    result=v.significance([10,2,1,0],3)
    assert result["bonferroni"]==.375 and result["nonzero"]==3
    assert v.significance([0],10)["bonferroni"] is None
    risk=v.dependence([dict(A=-1,B=-2),dict(A=-2,B=-4),dict(A=2,B=4)])
    assert risk["simultaneous_worst"]==-6
    assert risk["highest"][0]["joint_losses"]==2 and risk["highest"][0]["rho"]==1


def test_drill_evidence_and_repeated_startup():
    from research_backend.app.markets import learning,review
    from research_backend.app.markets.contracts import digest
    bars=[[OPEN+i*60000,100,101,99,100,10] for i in range(30)]
    data=review.indicators(bars,100)
    assert data==pytest.approx(dict(RSI=50,EMA=1,ATR=.02,MACD=0,VWAP=1))
    day=history.publish(Session(venue="NSE",symbol="TEST",day="2026-02-02"),
                        "KITE","TRADE","test",bars,OPEN+1800000)
    body=dict(result=dict(net=-5,gross=1,planned_loss=10,status="CLOSED",scale=100,currency="INR"),
              request=dict(side="BUY",note="fixture"))
    key=digest(body)
    with db.transaction() as conn:
        conn.execute("INSERT INTO journal_entries VALUES(?)",("link",))
        conn.execute("INSERT INTO market_study VALUES(?,?,?,?,?)",(key,day["id"],canonical(body),"link","today"))
    assert learning.grade(key,"LOSS")["correct"]==0
    with db.transaction() as conn:
        store.install(conn)
    assert learning.grade(key,"FRICTION")["answer"]=="LOSS"
    weekly=learning.progress("NSE","2026-02-02")["periods"]["weekly"]
    assert weekly["competency"]["FRICTION"]==dict(attempts=1,correct=0)


def test_macro_source_date_exclusions():
    from scripts.public_catalog import series
    raw=b"observation_date,DEXINUS\n2025-01-01,\n2025-01-02,85.5\n"
    assert series(raw,"DEXINUS")==([["2025-01-02",85.5]],1)


def test_dispute_cannot_be_bypassed_with_nonoverlapping_revision():
    from research_backend.app.markets import desk
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    def publish(i,v):
        return history.publish(spec,"KITE","TRADE","M1",[[OPEN+i*60000,100,100,100,100,v]],OPEN+180000)
    chosen=publish(0,1)
    publish(0,2)
    other=publish(1,4)
    assert history.read(other["id"],inspection=True).get("quarantined")
    desk.resolve_revision(desk.SelectionReview(selected=chosen["id"],reviewer="fixture",rationale="Reviewed source volumes"))
    assert history.read(chosen["id"])
    later=publish(2,5)
    with pytest.raises(HTTPException):
        history.read(later["id"])
    assert history.read(chosen["id"])


@pytest.mark.parametrize("defect",["late_start","reordered","future","falling_volume"])
def test_open_review_rejects_ineligible_ranges(monkeypatch,defect):
    from research_backend.app.markets import learning
    account(monkeypatch,delay=420001)
    with db.transaction() as conn:
        if defect=="late_start":
            conn.execute("UPDATE market_capture SET started=?",(OPEN+60000,))
        for i in range(1,8):
            ms=OPEN+60000*i
            px=10000+(500 if i>=6 else 0)
            volume=50+10*i+(50 if i>=6 else 0)
            if defect=="falling_volume" and i==7:
                volume=1
            received=ms-1 if defect=="future" and i==7 else ms
            observed=ms-60000 if defect=="reordered" and i==3 else ms
            conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                         ("a"*32,i+1,"TEST",observed,received,px-1,px+1,px,volume,"OBSERVED"))
        conn.execute("UPDATE market_capture SET observations=8")
    rows=[dict(symbol="TEST",status="WATCH")]
    learning.after_open(rows,"NSE",datetime.fromtimestamp(OPEN/1000,IST).date(),OPEN+420001)
    assert rows[0]["status"]=="NO TRADE"


@pytest.mark.parametrize("corrupt",["closed","capital","cursor","pending","fills"])
def test_emergency_cannot_clear_damaged_flat_state(monkeypatch,corrupt):
    account(monkeypatch,delay=3000)
    safety.emergency()
    forward.step("acct")
    with db.transaction() as conn:
        state=json.loads(conn.execute("SELECT state FROM desk_forward").fetchone()[0])
        if corrupt=="closed":
            state["book"]["closed"]=None
        elif corrupt=="capital":
            state["book"]["initial"]=state["book"]["cash"]=42
        elif corrupt=="cursor":
            conn.execute("UPDATE desk_forward SET cursor=0")
        elif corrupt=="pending":
            state["lanes"]["TEST"]["pending"]={}
        else:
            state["book"]["fills"]=[dict(symbol="TEST",side=n,net=0,quantity=1) for n in (-1,1)]
        conn.execute("UPDATE desk_forward SET state=?",(canonical(state),))
    with pytest.raises(HTTPException):
        safety.reset()
    assert safety.lock_status()["locked"]


def test_saved_matching_version_and_disputed_peer():
    from research_backend.app.markets import validation,tape
    version=validation.save(validation.Save(venue="NSE",name="Saved",expected=0,rules=RULES))["id"]
    assert pf.saved_version("NSE",RULES)==version and pf.saved_version("BSE",RULES) is None
    spec=Session(venue="NSE",symbol="PEER",day="2026-02-02")
    def publish(volume):
        return history.publish(spec,"KITE","TRADE","M1",[[OPEN,100,100,100,100,volume]],OPEN+60000)["id"]
    peer=publish(10)
    payload=dict(source="a"*64,events=[dict(window=dict(matched=[dict(id=peer)]))])
    before=tape.report("REVIEW",payload)
    publish(20)
    assert tape.saved(before["id"]).get("quarantined")
    with pytest.raises(HTTPException):
        tape.report("REVIEW",payload)


def test_live_chart_partial_receipt_boundaries(monkeypatch):
    from research_backend.app.markets import tape
    account(monkeypatch)
    with db.transaction() as conn:
        conn.execute("UPDATE market_capture SET started=?,observations=4",(OPEN+1,))
        for i,delay in [(1,10),(2,60001),(3,1)]:
            ms=OPEN+i*60000
            conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("a"*32,i+1,"TEST",ms,ms+delay,99,101,100,50+i,"OBSERVED"))
    chart=tape.live("a"*32,"TEST")
    assert chart["incomplete"]==[OPEN,OPEN+120000]
    assert chart["flagged"] and len(chart["bars"])==4


def test_missing_register_cannot_override_frozen_identity():
    from research_backend.app.markets import acquisition
    listing=dict(venue="NSE",symbol="TEST",isin="INE000A01001",start="2025-01-01",source="https://example.org")
    registry=acquisition.register(acquisition.Register(listings=[listing]))
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    bars=[[OPEN+60000*i,100,101,99,100,10] for i in range(375)]
    key=history.publish(spec,"UPSTOX","TRADE","NSE_EQ|INE000A01002",bars,OPEN+375*60000)["id"]
    with pytest.raises(HTTPException):
        pf.load_sessions(pf.Run(ids=[key],rules=RULES,registry_id=registry["id"]))


def test_drift_promotes_only_independent_full_paper_samples(monkeypatch):
    from research_backend.app.markets import validation
    symbols=["EQ"+str(i) for i in range(6)]
    rules=RULES.model_copy(update=dict(window=5,slots=6,daily_loss=1000,slip=0))
    version=validation.save(validation.Save(name="Paper sample",expected=0,venue="NSE",rules=rules))
    ids=[]
    for n in range(12):
        start=OPEN+n*86400000
        day=datetime.fromtimestamp(start/1000,IST).date().isoformat()
        calendar.save(calendar.Override(venue="NSE",day=day,closed=False,start="09:15",end="09:25",
                                        reference="fixture calendar"))
        if n<6:
            for s in symbols:
                spec=Session(venue="NSE",symbol=s,day=day)
                bars=[]
                for i in range(10):
                    price=10000 if i<5 else 10100 if i<7 else 10170
                    bars.append([start+i*60000,price,price,price,price,10])
                ids.append(history.publish(spec,"KITE","TRADE","fixture",bars,start+600000)["id"])
            if n==5:
                report=pf.backtest(pf.Run(ids=ids,rules=rules,holdout="2026-02-03"))
                assert report["matching_version"]==version["id"]
                assert report["periods"]["holdout"]["summary"]["trades"]==30
            continue
        session=f"{n:032x}"
        clock=start-1000
        monkeypatch.setattr(providers,"now",lambda:clock)
        with db.transaction() as conn:
            conn.execute("UPDATE market_capture SET state='COMPLETE'")
            conn.execute("""INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state)
                VALUES(?,?,?,?,?,?,?,'RUNNING')""",(session,"NSE","KITE",canonical(symbols),clock,start+600000,clock))
        key=forward.create(forward.Start(session=session,rules=rules))["id"]
        seq=0
        for seconds in [0,60,120,180,240,300,360,361,420,480,540]:
            price=10000 if seconds<300 else 10100 if seconds<420 else (10300 if n<11 else 9500)
            clock=start+seconds*1000
            with db.transaction() as conn:
                for s in symbols:
                    seq+=1
                    conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (session,seq,s,clock,clock,price,price,price,seconds+1,"OBSERVED"))
                conn.execute("UPDATE market_capture SET observations=?,heartbeat=? WHERE id=?",(seq,clock,session))
            forward.step(key)
        if n in (9,10,11):
            pooled=validation.drift("NSE")[0]
            assert pooled["trades"]==6*(n-5)
            assert pooled["eligibility"]=={9:"RESEARCH_ONLY",10:"PAPER_ELIGIBLE",11:"DEMOTED"}[n]
    assert not pooled["acknowledged"]
    validation.acknowledge(pooled["alert"],"NSE")
    with db.transaction() as conn:
        store.install(conn)
    assert validation.drift("NSE")[0]["acknowledged"]


@pytest.mark.parametrize("changed",["volume","isin"])
def test_audit_provider_correction_at_import(changed):
    from research_backend.app.markets import acquisition, desk, sources
    day=datetime.fromtimestamp(OPEN/1000,IST).date()
    instrument=sources.Stock(venue="NSE",symbol="TEST",isin="INE000A01001")
    def save(asset,v):
        return sources.store_days(asset,[["2026-02-02T09:15:00+05:30",100,101,99,100,v]],day,day)[0]
    first=save(instrument,100)
    other=save(instrument.model_copy(update=dict(isin="INE000A01002")) if changed=="isin" else instrument,
               101 if changed=="volume" else 100)
    assert other["status"]=="CONFLICT"
    for item in (first,other):
        with pytest.raises(HTTPException):
            history.read(item["id"])
    review=dict(selected=first["id"],reviewer="fixture",rationale="Verified exchange revision")
    if changed=="isin":
        with pytest.raises(HTTPException):
            desk.resolve_revision(desk.SelectionReview(**review))
        reg=acquisition.register(acquisition.Register(listings=[dict(**instrument.model_dump(),
            source="https://example.org/identity",start="2025-01-01")]))
        review["registry_id"]=reg["id"]
        with pytest.raises(HTTPException):
            desk.resolve_revision(desk.SelectionReview(**dict(review,selected=other["id"])))
    desk.resolve_revision(desk.SelectionReview(**review))
    assert history.read(first["id"])["bars"][0][-1]==100
    assert save(instrument,100)["id"]==first["id"]


@pytest.mark.parametrize("defect",["stale","no_receipt","future","reordered"])
def test_audit_stale_smt_peer_never_fills(defect):
    peer=dict(bars=[[OPEN,100,105,95,100,10]],last_received=OPEN+60001,last_observed=OPEN+60000)
    if defect=="no_receipt":
        del peer["last_received"]
    if defect=="future":
        peer["last_received"]=OPEN+75000
    if defect=="reordered":
        peer["last_observed"]=OPEN+61000
    at=OPEN+(72000 if defect=="stale" else 62000)
    lane=dict(evaluated=OPEN,bars=[],pending=dict(side=1,after=OPEN+61000,until=OPEN+120000,peers=["PEER"]))
    state=dict(venue="NSE",book=pf.new(RULES),version=5,start=OPEN,end=OPEN+375*60000,ignored=0,
               lanes=dict(TEST=lane,PEER=peer))
    session=dict(state="RUNNING",started=OPEN,heartbeat=at,deadline=state["end"])
    q=dict(observed=at,received=at,symbol="TEST",quality="OBSERVED",last=10000,bid=9999,ask=10001,volume=100)
    forward.apply(state,RULES,q,at,session)
    assert not state["book"]["fills"] and not lane.get("pending")
    assert lane["result"]=="INSUFFICIENT_DATA"


def test_audit_revised_calendar_during_collection(monkeypatch):
    spec=automation.Schedule(venue="NSE",enabled=True)
    automation.configure(spec)
    day="2026-02-02"
    monkeypatch.setattr(providers,"now",lambda:OPEN-120000)
    token=automation.claim(spec,day,"PREMARKET")
    calendar.save(calendar.Override(venue="NSE",day=day,closed=True,reference="Revised notice"))
    result=automation.publish(spec,day,"PREMARKET",token,dict(watchlist=dict(asof=OPEN-120000,rows=[dict(status="WATCH")])),{})
    assert not result["results"].get("watchlist") and result["skip"]


def test_audit_premarket_rejects_nonconsecutive_days(monkeypatch):
    from research_backend.app.markets import learning
    monkeypatch.setattr(providers,"now",lambda:OPEN-120000)
    for label,vol in (("2026-01-27",10),("2026-01-30",100)):
        spec=Session(venue="NSE",day=label,symbol="TEST")
        start=int(spec.bounds[0].timestamp()*1000)
        bars=[[start+i*60000,100,101,99,100,vol] for i in range(375)]
        history.publish(spec,"KITE","TRADE","M1",bars,start+375*60000)
    intelligence.ingest(intelligence.Batch(items=[intelligence.Fact(venue="NSE",symbol="TEST",
        kind="NEWS",title="Fixture headline",published="2026-02-02T08:00:00+05:30",source="https://example.org/news")]))
    row=learning.premarket("NSE")["rows"][0]
    assert row["status"]=="NO TRADE" and row["change"] is None


def test_audit_unpriced_manual_exit_and_early_exit():
    from research_backend.app.markets import learning
    book=pf.new(RULES)
    pf.enter(book,RULES,"NSE","TEST",1,10000,OPEN)
    assert not learning.ledger_flags(book)
    pf.close(book,RULES,"NSE","TEST",OPEN+1000,10001,"MANUAL_EXIT")
    assert "EARLY_EXIT" in {f["flag"] for f in learning.ledger_flags(book)}


def test_audit_financial_scope_from_join():
    from research_backend.app.markets import financials
    from research_backend.app.markets.contracts import Instrument
    records={}
    for endpoint,values in (("key-metrics",dict(marketCap=800,enterpriseValue=450,returnOnInvestedCapital=.12)),
                            ("balance-sheet-statement",dict(totalDebt=25,cashAndCashEquivalents=10)),
                            ("income-statement",dict(ebitda=60,operatingIncome=20,interestExpense=0,revenue=90)),
                            ("cash-flow-statement",dict(freeCashFlow=10))):
        records[endpoint]=[dict(symbol="TEST.NS",date=f"{year}-03-31",reportedCurrency="INR",
            period="FY",scope="consolidated",**values) for year in (2022,2023,2024)]
    annual=financials.annual(records,"TEST.NS")
    f=financials.fact(Instrument(venue="NSE",symbol="TEST"),annual,"IT","2025-01-01T00:00:00Z")
    assert f.scope=="CONSOLIDATED"
    records["balance-sheet-statement"][-1]["scope"]="STANDALONE"
    with pytest.raises(HTTPException):
        financials.annual(records,"TEST.NS")


@pytest.mark.parametrize("venue",["NSE","BSE"])
def test_audit_filing_ties_and_late_amendments(venue,monkeypatch):
    from research_backend.app.markets.contracts import digest
    server=OPEN
    monkeypatch.setattr(providers,"now",lambda:server)
    def record(symbol,ev,sector="IT",exchange=venue):
        return intelligence.Fact(venue=exchange,symbol=symbol,kind="FINANCIAL",sector=sector,
                    frequency="QUARTERLY",period="2025-Q3",scope="CONSOLIDATED",currency="INR",
                    title="Quarterly results",published="2025-12-31T12:30:00+05:30",
                    source="https://example.org/results",values=dict(ev=ev,ebitda=2,fcf=1,
                        market_cap=0,cash=8,debt=5,roic1=1,roic2=2,roic3=3))
    facts=[record("TEST",10),record("PEER",8),record("PEER",16),record("EXTRA",700,"Retail"),
           record("CROSS",900,exchange="NSE" if venue=="BSE" else "BSE")]
    intelligence.ingest(intelligence.Batch(items=facts))
    peer=max(facts[1:3],key=lambda f:digest({k:v for k,v in f.model_dump().items()
                                               if k=="occurs" or v is not None}))
    server+=1000
    intelligence.ingest(intelligence.Batch(items=[record("PEER",6)]))
    def latest(at):
        return intelligence.enrich([dict(symbol="TEST")],venue,at,"QUARTERLY","CONSOLIDATED")[0]
    before=latest(OPEN)
    assert before["peer_median"]==peer.values["ev"]/2 and before["peer_count"]==1
    assert before["fcf_yield"] is None and latest(server)["peer_median"]==3
    assert "ev_ebitda" not in intelligence.enrich([dict(symbol="TEST")],venue,server,"ANNUAL")[0]


def test_audit_missing_market_day_is_distinct_from_verified_closure():
    from research_backend.app.markets import sources
    stock=sources.Stock(venue="NSE",symbol="TEST",isin="INE000A01001")
    first=datetime(2026,12,24).date()
    last=datetime(2026,12,25).date()
    rows=sources.store_days(stock,[],first,last)
    assert [r["status"] for r in rows]==["NO_DATA","CLOSED"]


def test_audit_scheduled_job_cannot_publish_in_expired_window(monkeypatch):
    spec=automation.Schedule(venue="NSE",enabled=True)
    automation.configure(spec)
    now=OPEN-5000
    monkeypatch.setattr(providers,"now",lambda:now)
    day="2026-02-02"
    token=automation.claim(spec,day,"PREMARKET")
    old=now
    now=OPEN+1
    result=automation.publish(spec,day,"PREMARKET",token,dict(watchlist=dict(asof=old,rows=[dict(status="WATCH")])),{})
    assert "watchlist" not in result["results"] and result["skip"]


def test_audit_transport_change_veto_and_frozen_rewind(monkeypatch):
    account(monkeypatch,delay=3000,observed=2000)
    with db.transaction() as conn:
        state=json.loads(conn.execute("SELECT state FROM desk_forward").fetchone()[0])
        state.update(version=5,transport=0)
        conn.execute("UPDATE desk_forward SET state=?",(canonical(state),))
        conn.execute("INSERT INTO desk_transport VALUES(?,?,?,?)",("a"*32,1,"SNAPSHOT",OPEN+1000))
    forward.step("acct")
    assert not forward.accounts()[0]["fills"]
    frozen=forward.replay("acct","a"*32,1)
    assert frozen["traces"]["TEST"]["reason"]=="TRANSPORT_CHANGE" and not frozen["book"]["fills"]


def test_audit_incremental_queue_checkpoint_and_cancel(monkeypatch):
    from research_backend.app.markets import acquisition as ac,imports
    from concurrent.futures import ThreadPoolExecutor
    dates=dict(start="2026-01-29",end="2026-01-29")
    monkeypatch.setattr(providers,"now",lambda:OPEN)
    req=ac.Request(kind="FX",incremental=True,fx=imports.FXRange(symbol="EURUSD",**dates),**dates)
    job=ac.enqueue(req)["job"]
    with db.transaction() as conn:
        conn.execute("UPDATE archive_page SET status='DONE' WHERE job=?",(job,))
    with ThreadPoolExecutor(max_workers=3) as pool:
        claims=list(pool.map(lambda _:ac.claim(),range(3)))
    rows=[r for r in claims if r]
    assert len(rows)==1 and rows[0]["page"]==1
    assert json.loads(rows[0]["payload"])[1]["start"]=="2026-01-30"
    ac.control(job,"cancel")
    with db.transaction() as conn:
        store.install(conn)
    assert not ac.progress(job)["follow"]["enabled"] and ac.claim() is None
    ac.control(job,"resume")
    assert ac.claim()["page"]==1
    with db.transaction() as conn:
        conn.execute("UPDATE archive_page SET status='DONE' WHERE job=?",(job,))
    assert ac.claim()["page"]==2
    assert ac.progress(job)["follow"]["through"]=="2026-01-31"


def test_audit_mapped_history_does_not_use_current_alias(monkeypatch):
    import asyncio
    from research_backend.app.markets import acquisition as ac,sources
    stock=dict(venue="NSE",symbol="OLD",isin="INE000A01001")
    mapping=ac.register(ac.Register(listings=[dict(stock,start="2025-01-01",end="2026-02-03",
        source="https://example.org/rename")]))
    args=dict(**stock,start="2026-02-02",end="2026-02-02",registry_id=mapping["id"])
    monkeypatch.setattr(sources,"market_quotes",lambda *_:pytest.fail("current master lookup"))
    async def fake(path):
        assert "INE000A01001" in path
        return {"candles":[["2026-02-02T09:15:00+05:30",100,101,99,100,10]]}
    monkeypatch.setattr(sources,"fetch",fake)
    proof=asyncio.run(sources.india(sources.HistoryRange(**args)))
    assert proof["rows"][0]["status"]=="PARTIAL"
    assert proof["request"]["registry_id"]==mapping["id"]
    with pytest.raises(HTTPException):
        asyncio.run(sources.india(sources.HistoryRange(**dict(args,end="2026-02-03"))))
    req=ac.Request(assets=[sources.Stock(**stock)],kind="INDIA",start=args["start"],end=args["end"],
                   incremental=True,registry_id=mapping["id"])
    job=ac.enqueue(req)["job"]
    assert json.loads(ac.claim()["payload"])[1]["registry_id"]==mapping["id"]
    with db.transaction() as conn:
        conn.execute("UPDATE archive_page SET status='DONE' WHERE job=?",(job,))
    assert ac.claim() is None and not ac.progress(job)["follow"]["enabled"]


def test_audit_exact_rule_identity_and_cross_venue(monkeypatch):
    from research_backend.app.markets import validation,desk
    versions=[validation.save(validation.Save(name=n,expected=0,venue="NSE",rules=RULES))["id"]
              for n in ("Alpha","Beta")]
    spec=Session(venue="NSE",symbol="TEST",day="2026-02-02")
    bars=[[OPEN+60000*i,100,101,99,100,10] for i in range(375)]
    key=history.publish(spec,"KITE","TRADE","fixture",bars,OPEN+375*60000)["id"]
    run=pf.Run(ids=[key],rules=RULES,rule_id=versions[0])
    report=pf.backtest(run)
    assert report["matching_version"]==versions[0] and not desk.reports("PORTFOLIO","BSE")
    with pytest.raises(HTTPException):
        pf.backtest(run.model_copy(update=dict(rules=RULES.model_copy(update=dict(window=15)))))
    with pytest.raises(HTTPException):
        pf.saved_version("BSE",RULES,versions[0])
    account(monkeypatch,delay=3000)
    with db.transaction() as conn:
        conn.execute("UPDATE desk_forward SET config=?",(canonical(RULES.model_copy(update=dict(window=15)).model_dump()),))
    start=forward.Start(session="a"*32,rules=RULES,rule_id=versions[0])
    new=forward.create(start)
    state=json.loads(db.one("SELECT state FROM desk_forward WHERE id=?",(new["id"],))["state"])
    assert state["matching_version"]==versions[0] and forward.create(start)==new
    with pytest.raises(HTTPException):
        forward.create(start.model_copy(update=dict(rule_id=versions[1])))


def test_audit_feed_and_session_comparability():
    from research_backend.app.markets import validation
    first=validation.sample_key("KITE_NSE",[[OPEN,OPEN+375*60000]])
    assert first==validation.sample_key("KITE_NSE",[[OPEN+86400000,OPEN+86400000+375*60000]])
    assert first!=validation.sample_key("UPSTOX",[[OPEN,OPEN+375*60000]])
    assert first!=validation.sample_key("KITE_NSE",[[OPEN,OPEN+100*60000],[OPEN+105*60000,OPEN+375*60000]])


def test_audit_dated_identity_rejects_noncanonical_dates():
    from research_backend.app.markets import sources
    with pytest.raises(HTTPException):
        sources.span("20260201","20260202",90)


def test_audit_live_smt_near_boundary():
    peer=dict(bars=[[OPEN,100,105,95,100,10]],last_received=OPEN+60001,last_observed=OPEN+60000)
    at=OPEN+70000
    lane=dict(evaluated=OPEN,bars=[],pending=dict(side=1,after=OPEN+61000,until=OPEN+120000,peers=["PEER"]))
    state=dict(venue="NSE",book=pf.new(RULES),version=5,start=OPEN,end=OPEN+375*60000,ignored=0,
               lanes=dict(TEST=lane,PEER=peer))
    session=dict(state="RUNNING",started=OPEN,heartbeat=at,deadline=state["end"])
    q=dict(observed=at,received=at,symbol="TEST",quality="OBSERVED",last=10000,bid=9999,ask=10001,volume=100)
    forward.apply(state,RULES,q,at,session)
    assert len(state["book"]["fills"])==1 and not lane.get("pending")


def test_workspace_venue_filters_before_recording_and_account_limits(monkeypatch):
    from research_backend.app.markets import capture, desk, routes
    account(monkeypatch)
    with db.transaction() as conn:
        conn.execute("UPDATE market_capture SET state='COMPLETE'")
        for n in range(55):
            venue = "FX" if n == 54 else "BSE"
            key = f"{n:032x}"
            conn.execute("""INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state)
                            VALUES(?,?,?,?,?,?,?,'COMPLETE')""",
                         (key,venue,"OANDA" if venue=="FX" else "KITE",'["TEST"]',OPEN,OPEN+600000,OPEN))
            if venue=="BSE":
                conn.execute("""INSERT INTO desk_forward SELECT ?,?,config,json_set(state,'$.venue','BSE'),
                                cursor,created+?,status,updated+? FROM desk_forward WHERE id='acct'""",
                             (key,key,n+1,n+1))
    assert len(capture.list_sessions()) == 50
    assert [r["id"] for r in routes.captures("NSE")] == ["a"*32]
    assert [r["venue"] for r in routes.captures("FX")] == ["FX"]
    assert len(desk.forward_accounts("BSE")) == 30
    assert [r["id"] for r in desk.forward_accounts("NSE")] == ["acct"]
    assert not desk.forward_accounts("FX")


def test_workspace_download_control_checks_every_page_before_mutation():
    from fastapi import FastAPI
    from research_backend.app.markets import acquisition
    app = FastAPI()
    app.include_router(acquisition.router)
    dates = dict(start="2023-01-03", end="2023-01-03")
    with TestClient(app) as client:
        fx = client.post("/archive/queue", json=dict(kind="FX", incremental=True,
                         fx=dict(symbol="EURUSD", **dates), **dates)).json()["job"]
        path = "/archive/queue/" + fx
        assert client.post(path + "/cancel?venue=NSE").status_code == 409
        result = client.get(path).json()
        assert result["counts"] == [{"status": "QUEUED", "n": 1}]
        assert result["follow"]["enabled"] == 1
        assert client.post(path + "/cancel?venue=FX").status_code == 200
        assert client.post(path + "/resume?venue=BSE").status_code == 409
        assert client.get(path).json()["follow"]["enabled"] == 0
        assert client.post(path + "/resume?venue=FX").status_code == 200

        assets = [dict(venue=v, symbol="TEST", isin="INE000A01001") for v in ("NSE", "BSE")]
        for rows in [assets[:1], assets]:
            job = client.post("/archive/queue", json=dict(kind="INDIA", assets=rows, **dates)).json()["job"]
            path = "/archive/queue/" + job
            assert client.post(path + "/cancel?venue=BSE").status_code == 409
            if len(rows) == 2:
                assert client.post(path + "/cancel?venue=NSE").status_code == 409
                assert client.post(path + "/cancel").status_code == 200
            else:
                assert client.post(path + "/cancel?venue=NSE").status_code == 200
