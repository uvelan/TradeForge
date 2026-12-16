"""No broker or external downloads are required for the routing tests."""
import lzma
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from research_backend.app.markets import daily_adapters as adapters, daily_history, minute_routing as minute
from research_backend.app.markets import quote_routing as live, providers
from research_backend.tests.test_daily_workspace import prices


@pytest.fixture
def desk(client, monkeypatch):
    from research_backend.app.main import app
    monkeypatch.setattr(daily_history,"fetch",prices)
    origin = "http://127.0.0.1:4180"
    return TestClient(app,base_url=origin,client=("127.0.0.1",4545),headers={"Origin":origin})


FX = dict(venue="FX", symbol="EURUSD", priority=["MT5","Swissquote"])
IN = dict(venue="BSE", symbol="INFY", priority=["Kite","Upstox"])


@pytest.mark.parametrize("req",[FX,IN])
def test_monitor_rejects_stale_and_recovers(desk,monkeypatch,req):
    now = 1780000000000
    monkeypatch.setattr(providers,"now",lambda:now)
    delays = [11000,1000]

    async def read(inst,name):
        i = req["priority"].index(name)
        return dict(symbol=req["symbol"],observed=now-delays[i],bid=10000+i*30,
                    ask=10004+i*30,quality="OBSERVED")
    monkeypatch.setattr(live,"read_quote",read)
    def check(**kwargs):
        r=desk.post("/api/markets/monitor",json=req|kwargs)
        assert r.status_code==200
        return r.json()
    assert check()["selected"]==req["priority"][1]
    delays[0]=1000
    row=check()
    assert row["selected"]==req["priority"][0] and row["alert"]
    assert row["providers"][0]["midpoint"]==10002
    assert check(threshold=100)["alert"] is False
    assert check(priority=req["priority"][::-1])["selected"]==req["priority"][1]
    delays[1]=9000
    assert check()["gap"] is None
    delays[:]=[-6000,20000]
    assert check()["selected"] is None


def test_provider_scope_and_failures(desk,monkeypatch):
    async def broken(*args):
        raise RuntimeError("private broker trace")
    monkeypatch.setattr(live,"read_quote",broken)
    url="/api/markets/monitor"
    result=desk.post(url,json=FX)
    assert result.status_code==200 and result.json()["selected"] is None and "private" not in result.text
    for extra in [dict(priority=["MT5","Kite"]),dict(priority=["MT5","MT5"]),dict(broker_symbol="USDJPY")]:
        assert desk.post(url,json=FX|extra).status_code==422
    assert desk.post(url,json=FX,headers={"Origin":"https://invalid.example"}).status_code==403


def test_upstox_exact_isin(monkeypatch):
    import asyncio
    monkeypatch.setattr(live.sources,"token",lambda:"fixture")
    monkeypatch.setattr(providers,"throttle",lambda *a:None)
    async def fetch(path,params):
        return [dict(trading_symbol="INFY",isin="INE009A01021",exchange="BSE",
                     instrument_key="BSE_EQ|INE009A01021",segment="BSE_EQ",instrument_type="EQ")]
    async def quotes(assets):
        return [assets[0].key]
    monkeypatch.setattr(live.sources,"fetch",fetch)
    monkeypatch.setattr(live.sources,"market_quotes",quotes)
    assert asyncio.run(live.upstox(live.Monitor(**IN)))=="BSE_EQ|INE009A01021"
    with pytest.raises(ValueError):
        asyncio.run(live.upstox(live.Monitor(**(IN|dict(venue="NSE")))))


@pytest.mark.parametrize("scope,order",[(FX,["MT5","Dukascopy","Yahoo"]),(IN,["Kite","Yahoo"])])
def test_daily_fallback_is_single_source_and_pinned(desk,monkeypatch,scope,order):
    calls=[]
    def read(name,req,start,end):
        calls.append(name)
        if name==order[0]:
            return [adapters.bar(start,1,1,1,1,3)], {}
        bars=[adapters.bar(start+timedelta(days=i),1,1,1,1,3) for i in range(68)]
        return bars,dict(exchange=name)
    monkeypatch.setattr(adapters,"read",read)
    req=scope|dict(priority=order,start="2025-01-01",end="2025-03-10")
    saved=desk.post("/api/markets/daily/history",json=req)
    assert saved.status_code==200,saved.text[:150]
    data=saved.json()
    assert data["routing"]["selected"]==order[1] and len(data["routing"]["failures"])==1
    report=desk.post("/api/markets/daily/run",json=dict(venue=scope["venue"],symbol=scope["symbol"],
                     source=data["id"],rules=dict(fast=2,slow=5))).json()
    assert report["data"]["quality"]["providers"]==[data["data"]["provider"]]
    assert calls==[n for n in order if n!="Yahoo"]
    req["basis"]="ADJUSTED"
    assert desk.post("/api/markets/daily/history",json=req).json()["data"]["provider"]=="yfinance"


def test_archive_price_order_and_defensive_limits():
    raw=adapters.DAY.pack(0,100000,100200,99000,101000,30)
    row,=adapters.decode_year(lzma.compress(raw),2024,100000)
    assert row["close"]==1.002 and row["low"]==.99 and row["high"]==1.01
    for bad in (raw+raw,raw[:-1],raw*400):
        with pytest.raises(HTTPException):
            list(adapters.decode_year(lzma.compress(bad),2024,100000))


def test_minutes_select_best_coverage_without_splicing(desk,monkeypatch):
    day="2025-01-08"
    base=int(datetime(2025,1,8,tzinfo=UTC).timestamp()*1000)
    async def candidate(req,name,cutoff):
        indexes=[1,2] if name=="MT5" else [0,1,3]
        return [[base+i*60000,1,1,1,1,3] for i in indexes],name
    monkeypatch.setattr(minute,"candidate",candidate)
    req=FX|dict(day=day,priority=["MT5","Yahoo"])
    r=desk.post("/api/markets/history/automatic",json=req)
    assert r.status_code==200,r.text[:180]
    assert r.json()["provider"]=="YAHOO" and r.json()["missing"]==1437
    assert len(r.json()["bars"])==3
    assert desk.post("/api/markets/history/automatic",json=req|dict(priority=["Kite"])).status_code==422


def test_breakout_backtest_uses_complete_intervals_and_keeps_provenance(desk,monkeypatch):
    async def read(req,name,cutoff,minutes=1):
        start=cutoff-86400000
        rows=[[start+i*60000,100010,100050,100000,100020,60] for i in range(1440)
              if name!="MT5" or i!=750]
        return rows,name
    monkeypatch.setattr(minute,"candidate",read)
    data=FX|dict(timeframe="M5",priority=["MT5","Dukascopy","Yahoo"])
    response=desk.post("/api/markets/breakout",json=data)
    assert response.status_code==201,response.text[:200]
    saved=response.json()
    assert saved["result"]["source"]=="Dukascopy"
    assert saved["result"]["bars"]==288 and saved["result"]["omitted_intervals"]==0
    assert saved["result"]["warnings"]==["MT5 · 1 absent or incomplete intervals"]
    assert desk.get("/api/backtest/runs/"+saved["id"]).json()==saved
    response=desk.post("/api/markets/breakout",json=data|dict(priority=["MT5"]))
    assert response.json()["result"]["bars"]==150
    assert response.json()["result"]["omitted_intervals"]==1


def test_adjusted_prices_never_use_a_broker(desk,monkeypatch):
    monkeypatch.setattr(adapters,"read",lambda *args:pytest.fail("unexpected broker call"))
    data=IN|dict(start="2025-01-02",end="2025-04-02",priority=["Kite"],basis="ADJUSTED")
    assert desk.post("/api/markets/daily/history",json=data).status_code==422


def test_kite_daily_resolves_bse_token_and_validates_date(monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from datetime import date
    @asynccontextmanager
    async def client(venue):
        assert venue=="BSE"
        yield "stub"
    async def instruments(conn,symbols,venue):
        assert venue=="BSE" and symbols==["INFY"]
        return {"INFY":(1324,1)}
    async def get(conn,path,params):
        assert path=="/instruments/historical/1324/day"
        return {"candles":[["2025-01-03T00:00:00+0530",101,103,100,102,1200]]}
    monkeypatch.setattr(providers,"client",client)
    monkeypatch.setattr(providers,"instruments",instruments)
    monkeypatch.setattr(providers,"get",get)
    monkeypatch.setattr(providers,"throttle",lambda *args:None)
    spec=daily_history.History(venue="BSE",symbol="INFY",start="2025-01-01",end="2025-01-08")
    rows,meta=asyncio.run(adapters.kite(spec,date(2025,1,1),date(2025,1,8)))
    assert rows[0]["date"]=="2025-01-03" and meta["exchange"]=="BSE"
    with pytest.raises(HTTPException):
        asyncio.run(adapters.kite(spec,date(2025,1,6),date(2025,1,8)))


@pytest.mark.parametrize("step,count",[(60,2),(240,5)])
def test_hourly_window_is_continuous_on_every_weekday(step,count):
    from research_backend.app.markets.auto_breakout import window_days
    for offset in range(7):
        today=datetime(2026,12,14,tzinfo=UTC).date()+timedelta(days=offset)
        days=window_days(step,today)
        assert len(days)==count and days[-1]<today
        assert all(day.weekday()<5 for day in days)
        assert (days[-1]-days[0]).days==count-1


def test_hourly_breakout_never_splices_accounts(desk,monkeypatch):
    def hourly(req,minutes):
        assert minutes==60
        start=req.bounds[0]
        return [[(start+timedelta(hours=i)).isoformat(),1,1,1,1,10] for i in range(24)], req.day
    monkeypatch.setattr(minute,"mt5_rows",hourly)
    data=FX|dict(timeframe="H4",priority=["MT5"])
    assert desk.post("/api/markets/breakout",json=data).status_code==502
    monkeypatch.setattr(minute,"mt5_rows",lambda spec,minutes:(hourly(spec,minutes)[0],"verified-feed"))
    result=desk.post("/api/markets/breakout",json=data)
    assert result.status_code==201,result.text[:200]
    assert result.json()["result"]["bars"]==30
    assert result.json()["market"]["input_minutes"]==60


def test_kite_disconnected_during_probe_cannot_win(desk,monkeypatch):
    sessions=iter(["previous",None])
    monkeypatch.setattr(live.kite,"status",lambda request:dict(connection=next(sessions),venues={}))
    async def read(req,name):
        return dict(symbol=req.symbol,observed=providers.now(),bid=100,ask=102,quality="OBSERVED")
    monkeypatch.setattr(live,"read_quote",read)
    data=desk.post("/api/markets/monitor",json=IN).json()
    assert data["selected"]=="Upstox" and data["gap"] is None
    assert data["providers"][0]==dict(provider="Kite",quality="Session changed")


def test_disabled_venue_does_not_poll_kite(desk,monkeypatch):
    monkeypatch.setattr(live.kite,"status",lambda request:dict(connection="same",venues={"BSE":"disabled"}))
    async def read(req,name):
        assert name=="Upstox"
        raise HTTPException(503,"offline")
    monkeypatch.setattr(live,"read_quote",read)
    data=desk.post("/api/markets/monitor",json=IN).json()
    assert data["selected"] is None and data["providers"][0]["quality"]=="Access denied"


def test_quality_stays_frozen_after_calendar_change(desk,monkeypatch):
    scope=dict(symbol="TCS",venue="NSE")
    args=scope|dict(start="2025-01-01",end="2025-03-31")
    saved=desk.post("/api/markets/daily/history",json=args).json()
    request=scope|dict(source=saved["id"],rules=dict(fast=2,slow=5))
    original=desk.post("/api/markets/daily/run",json=request).json()
    monkeypatch.setattr(daily_history,"gaps",lambda *args:["2025-01-02"])
    assert desk.post("/api/markets/daily/run",json=request).json()==original
    invalid=scope|dict(source=saved["id"],cutoff="2025-03-13",rules=dict(account="USD"))
    assert desk.post("/api/markets/daily/signals",json=invalid).status_code==422
