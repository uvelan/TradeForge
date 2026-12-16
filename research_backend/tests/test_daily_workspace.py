"""Offline Yahoo adapter fixtures. The real provider is never contacted in CI."""
import sqlite3
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from research_backend.app.markets import daily_history as history, daily_engine as engine

BASE = "/api/markets/daily"
INST = dict(venue="NSE", symbol="TCS")
REQ = dict(**INST, start="2025-01-01", end="2025-04-30")
RULES = dict(fast=3, slow=10)


def prices(req, start, end):
    days = pd.bdate_range(start, end)
    frame = pd.DataFrame([dict(Open=i+100, Close=i+101, Low=i+99, High=i+102,
                               Volume=10, **{"Adj Close":(i+101)*.5}) for i in range(len(days))], index=days)
    return frame, dict(symbol=req.ticker, currency=req.currency,
                       exchangeName={"NSE":"NSI","BSE":"BSE","FX":"CCY"}[req.venue],
                       instrumentType="CURRENCY" if req.venue=="FX" else "EQUITY"), "fixture"


@pytest.fixture
def desk(client, monkeypatch):
    from research_backend.app.main import app
    monkeypatch.setattr(history, "fetch", prices)
    origin = "http://127.0.0.1:4180"
    # The client fixture already owns lifespan, including the isolated database.
    return TestClient(app, base_url=origin, client=("127.0.0.1", 4545), headers={"Origin":origin})


def post(desk, path, data, code=200):
    r = desk.post(BASE+path, json=data)
    assert r.status_code == code, r.text[:500]
    return r.json()


@pytest.mark.parametrize("venue,symbol,suffix", [("NSE","TCS",".NS"),("BSE","TCS",".BO"),("FX","EURUSD","=X")])
def test_auto_download_cache_and_replay(desk, monkeypatch, venue, symbol, suffix):
    inst = dict(venue=venue, symbol=symbol)
    req = REQ | inst
    result = post(desk, "/run", dict(**inst, history=req, rules=RULES, holdout="2025-03-01"))
    data = result["data"]
    assert data["periods"]["development"]["last"] < data["periods"]["holdout"]["first"]
    assert data["result"]["trades"][0]["buy"] == 110
    assert data["result"]["costs"] > 0
    monkeypatch.setattr(history,"fetch",lambda *args:pytest.fail("unexpected download"))
    source = post(desk,"/history",req)
    assert source["data"]["ticker"] == symbol+suffix
    assert source["id"] == data["source"]
    assert post(desk,"/run",dict(**inst,source=data["source"],rules=RULES,holdout="2025-03-01")) == result
    assert desk.get(BASE+"/item/"+source["id"], params=dict(**inst,kind="HISTORY")).json()==source
    post(desk,"/run",dict(venue="BSE" if venue!="BSE" else "NSE",symbol=symbol,source=data["source"],rules=RULES),404)


@pytest.mark.parametrize("problem", ["missing","ticker","currency","ohlc","duplicate","nan","empty","stale"])
def test_bad_refresh_never_replaces_archive(desk,monkeypatch,problem):
    old = post(desk,"/history",REQ)
    def bad(*args):
        f,m,v = prices(*args)
        if problem=="ticker":m["symbol"]="TCS.BO"
        if problem=="currency":m["currency"]="USD"
        if problem=="ohlc":f["High"]=0
        if problem=="duplicate":f.index=[f.index[0]]*len(f)
        if problem=="missing":f=f.drop(f.index[20])
        if problem=="nan":f["Open"]=float("nan")
        if problem=="empty":f=f.iloc[:0]
        if problem=="stale":f=f.iloc[:15]
        return f,m,v
    monkeypatch.setattr(history,"fetch",bad)
    post(desk,"/history",dict(**REQ,refresh=True),409 if problem=="missing" else 502)
    assert post(desk,"/history",REQ)==old


def test_revision_integrity_settings_and_chart_cutoff(desk,monkeypatch):
    from research_backend.app import db
    original = post(desk,"/history",REQ)
    adjusted = post(desk,"/history",dict(**REQ,basis="ADJUSTED"))
    assert adjusted["data"]["bars"][0]["close"]==50.5
    assert adjusted["id"]!=original["id"]
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute("DELETE FROM daily_research")
    layout = dict(**INST, expected=0, interval="1W", levels=[115], average=2, alert=105, basis="CLOSE")
    post(desk,"/layout",layout)
    post(desk,"/layout",layout,409)
    result = desk.get(BASE+"/chart",params=dict(**INST,source=original["id"],cutoff="2025-01-07")).json()
    assert result["crossings"]==["2025-01-07"] and result["bars"][-1]["close"]==105
    assert len(result["bars"])==2 and result["bars"][-1]["average"]==104
    def revised(*args):
        frame, meta, ver=prices(*args)
        frame.iloc[-1,frame.columns.get_loc("Close")]+=1
        return frame,meta,ver
    monkeypatch.setattr(history,"fetch",revised)
    new=post(desk,"/history",dict(**REQ,refresh=True))
    assert new["revision"]==2 and new["parent"]==original["id"]


def test_frozen_signal_plan_outcome_and_local_review(desk,monkeypatch):
    rule = dict(**INST, rules=RULES, name="Test rule", expected=0)
    saved = post(desk,"/rules",rule)
    post(desk,"/rules",rule,409)
    source=post(desk,"/history",REQ)
    event=post(desk,"/signals",dict(**INST,rule_id=saved["id"],source=source["id"],cutoff="2025-02-03"))
    plan=dict(**INST,action="LONG",entry=120,stop=110,target=140,capital=100000,risk=1,expected=0,
              thesis="Original reasoning",signal=event["id"])
    first=post(desk,"/plans",plan)
    assert first["data"]["units"]==100
    post(desk,"/plans",plan,409)
    post(desk,"/plans",dict(**INST,action="PASS",expected=1,thesis="New information"))
    checked=post(desk,"/review",dict(**INST,plan=first["id"]))["data"]
    assert checked["high"]==125 and checked["cutoff"]=="2025-02-03"
    assert checked["thesis"]=="Original reasoning" and checked["rule_id"]==saved["id"]
    assert "future" not in str(checked)
    outcome=dict(**INST,plan=first["id"],pnl=-500,lesson="Example paper lesson")
    assert post(desk,"/outcomes",outcome)["data"]["multiple"]==-.5
    post(desk,"/outcomes",outcome,409)
    post(desk,"/notes",dict(venue="BSE",symbol="TCS",text="Only on BSE"))
    journal=desk.get(BASE+"/journal",params=INST).json()["items"]
    assert len(journal)==3 and journal[-1]["reference"]==first["id"]
    assert desk.get(BASE+"/journal",params=dict(venue="NSE",symbol="INFY")).json()["items"]==[]


def test_denied_requests_and_mixed_venues(desk,monkeypatch):
    monkeypatch.setattr(history,"fetch",lambda *args:pytest.fail("no network"))
    assert desk.post(BASE+"/history",json=REQ,headers={"Origin":"https://example.org"}).status_code==403
    for patch in [dict(end="2099-01-01"),dict(start="2025-04-31"),dict(symbol="FOO/URL"),dict(venue="FX")]:
        post(desk,"/history",REQ|patch,422)
    post(desk,"/run",dict(venue="BSE",symbol="TCS",history=REQ,rules=RULES),422)
    post(desk,"/run",dict(**INST,history=REQ,rules=dict(fast=10,slow=5)),422)


def test_costs_and_breakout_use_prior_closes():
    rules=engine.Rules(fast=1,slow=2,capital=1000,method="BREAKOUT",fee_bps=0)
    bars=[dict(date=str(i),open=x,close=x,high=x,low=x) for i,x in enumerate([100,110,120,115,125])]
    states=engine.positions(bars,rules)
    assert states==[False,False,False,True,False,True]
    result=engine.simulate(bars,states,rules,3,5)
    assert result["trades"][0]["units"]==8 and result["net"]==pytest.approx(.08)
    assert engine.simulate(bars,states,rules.model_copy(update={"lot":10}),3,5)["missed"]==1


def test_walk_forward_and_market_breadth(desk):
    result=post(desk,"/run",dict(**INST,history=REQ,rules=RULES,holdout="2025-03-01",window=10,train=20))
    walk=result["data"]["walk"]
    assert len(walk)>1 and all(row["train_last"]<row["first"] for row in walk)
    post(desk,"/run",dict(**INST,history=REQ,rules=RULES,holdout="2025-01-15",train=30),422)
    post(desk,"/history",REQ|{"venue":"BSE"})
    view=desk.get(BASE+"/overview",params=dict(venue="NSE",cutoff="2025-02-03")).json()
    assert view["advances"]==1 and len(view["items"])==1
    assert view["items"][0]["date"]=="2025-02-03" and view["items"][0]["close"]==124


def test_fx_range_corrections_retain_source_and_do_not_change_fills(desk,monkeypatch):
    def fx(*args):
        frame,meta,v=prices(*args)
        frame["High"]=frame["Close"]-.01
        return frame,meta,v
    monkeypatch.setattr(history,"fetch",fx)
    data=post(desk,"/history",REQ|dict(venue="FX",symbol="EURUSD"))["data"]
    assert data["range_flags"]==len(data["bars"])
    first=data["bars"][0]
    assert first["reported_range"]==[99,100.99] and first["high"]==first["close"]==101
    post(desk,"/history",REQ,502)


def test_usd_account_converts_at_exit_and_charges_weekend_financing():
    rules = engine.Rules(account="USD", fast=1,slow=2,capital=1000,fee_bps=0,financing_bps=365)
    bars = [dict(date="2025-01-03",open=100,close=110),dict(date="2025-01-06",open=120,close=130)]
    result = engine.simulate(bars,[True,False],rules,0,2)
    trade = result["trades"][0]
    assert trade["units"] == 1000 and trade["financing"] == pytest.approx(.3)
    assert trade["pnl"] == pytest.approx(20000/120-.3)
    assert result["curve"][-1] == pytest.approx(1000+trade["pnl"])


def test_terminal_latest_prefers_recent_matching_close_without_network(desk, monkeypatch):
    req = dict(REQ,venue="FX",symbol="EURUSD")
    latest = BASE+"/forex/latest?symbol="
    assert desk.get(latest+"EURUSD").json() is None
    saved = post(desk,"/history",req)
    post(desk,"/history",dict(req,end="2025-02-28"))
    post(desk,"/history",dict(req,basis="ADJUSTED"))
    monkeypatch.setattr(history,"fetch",lambda *_:pytest.fail("unexpected Yahoo request"))
    assert desk.get(latest+"EURUSD").json()==saved
    assert desk.get(latest+"GBPUSD").json() is None
    assert desk.get(latest+"XAUUSD").status_code==422
