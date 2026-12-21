"""No broker or external downloads are required for the routing tests."""
import lzma
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from research_backend.app.markets import daily_adapters as adapters, daily_history, minute_routing as minute
from research_backend.app.markets import quote_routing as live, providers, yahoo_reference as yahoo
from research_backend.tests.test_daily_workspace import prices


@pytest.fixture
def desk(client, monkeypatch):
    from research_backend.app.main import app
    monkeypatch.setattr(app.state,"india_yahoo",yahoo.Cache(),raising=False)
    def offline(req):
        raise HTTPException(503,"offline")
    monkeypatch.setattr(yahoo,"download",offline)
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


def test_upstox_disconnected_during_probe_cannot_win(desk,monkeypatch):
    monkeypatch.setenv("TRADEFORGE_UPSTOX_ACCESS_TOKEN","fixture")
    async def read(req,name):
        if name=="Upstox":
            monkeypatch.delenv("TRADEFORGE_UPSTOX_ACCESS_TOKEN")
        return dict(symbol=req.symbol,observed=providers.now(),bid=100,ask=102,quality="OBSERVED")
    monkeypatch.setattr(live,"read_quote",read)
    data=desk.post("/api/markets/monitor",json=IN|dict(priority=["Upstox","Kite"])).json()
    assert data["selected"]=="Kite" and data["gap"] is None
    assert data["providers"][0]==dict(provider="Upstox",quality="Session changed")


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


OPEN_MS=int(datetime(2026,12,16,6,0,tzinfo=UTC).timestamp()*1000)


def reference_data(req, observed=OPEN_MS):
    return dict(provider="Yahoo Finance",symbol=req.symbol,venue=req.venue,
                ticker=req.symbol+(".NS" if req.venue=="NSE" else ".BO"),
                observed=observed,received=OPEN_MS,last=10010,previous=10000,
                points=[[observed-180000,10000],[observed-60000,10010]])


@pytest.mark.parametrize("venue,age,status",[
    ("NSE",0,"LIVE"),("NSE",30000,"DELAYED"),("NSE",90000,"STALE"),
    ("BSE",0,"DELAYED"),("BSE",900000,"DELAYED"),("BSE",990000,"STALE")])
def test_india_reference_is_last_only_and_session_aware(desk,monkeypatch,venue,age,status):
    monkeypatch.setattr(providers,"now",lambda:OPEN_MS)
    async def no_book(req,name):
        return dict(symbol=req.symbol,observed=OPEN_MS,bid=None,ask=None,quality="NO_BOOK")
    monkeypatch.setattr(live,"read_quote",no_book)
    monkeypatch.setattr(yahoo,"download",lambda req:reference_data(req,OPEN_MS-age))
    data=desk.post("/api/markets/monitor",json=IN|dict(venue=venue)).json()
    ref=data["reference"]
    assert data["selected"] is None and data["gap"] is None and not data["alert"]
    assert ref["status"]==status and ref["reference_only"] and ref["gap_minutes"]==1
    assert ref["observed"]==OPEN_MS-age and ref["last"]==10010
    assert not ({"bid","ask","depth","midpoint"} & ref.keys())


@pytest.mark.parametrize("venue",["NSE","BSE"])
def test_broker_recovery_takes_precedence_over_yahoo(desk,monkeypatch,venue):
    monkeypatch.setattr(providers,"now",lambda:OPEN_MS)
    calls=[]
    active=set()
    async def read(req,name):
        if name not in active:
            raise HTTPException(503,"offline")
        return providers.normalized(req,OPEN_MS,OPEN_MS,100,100.1)
    def download(req):
        calls.append(req.venue)
        return reference_data(req)
    monkeypatch.setattr(live,"read_quote",read)
    monkeypatch.setattr(yahoo,"download",download)
    def monitor(**kw):
        return desk.post("/api/markets/monitor",json=IN|dict(venue=venue)|kw).json()
    assert monitor(yahoo_fallback=False)["reference"] is None and not calls
    active.add("Kite")
    assert monitor()["selected"]=="Kite" and not calls
    active.clear()
    assert monitor()["reference"]["last"]==10010
    assert monitor()["reference"]["last"]==10010 and calls==[venue]
    active.add("Upstox")
    response=monitor()
    assert response["selected"]=="Upstox" and response["reference"] is None
    active.add("Kite")
    assert monitor()["selected"]=="Kite" and calls==[venue]


def test_yahoo_cache_isolates_listings_and_preserves_time_on_rate_limit(monkeypatch):
    clock=[0]
    monkeypatch.setattr(yahoo,"monotonic",lambda:clock[0])
    calls=[]
    def download(req):
        calls.append(req.venue)
        if len(calls)>2:
            raise HTTPException(429,"private upstream details")
        return reference_data(req)
    monkeypatch.setattr(yahoo,"download",download)
    cache=yahoo.Cache()
    req=live.Monitor(**IN)
    other=req.model_copy(update={"venue":"NSE"})
    assert cache.read(req)[0]["ticker"]=="INFY.BO"
    assert cache.read(other)[0]["ticker"]=="INFY.NS"
    clock[0]=19
    assert cache.read(req)[1] is None and len(calls)==2
    clock[0]=20
    data,error=cache.read(req)
    assert data["observed"]==OPEN_MS and error=="Rate limited"
    assert cache.read(other)[1]=="Rate limited"
    clock[0]=139
    assert cache.read(req)[1]=="Rate limited" and len(calls)==3
    clock[0]=140
    cache.read(req)
    assert len(calls)==4


def test_yahoo_closed_session_and_override(desk):
    from research_backend.app.markets import calendar
    req=live.Monitor(**IN)
    for now in (OPEN_MS+6*3600000,OPEN_MS+3*86400000):
        assert yahoo.classify(req,reference_data(req,now),now)["status"]=="MARKET CLOSED"
    calendar.save(calendar.Override(venue="BSE",day="2026-12-16",closed=True,reference="Fixture holiday"))
    assert yahoo.classify(req,reference_data(req),OPEN_MS)["status"]=="MARKET CLOSED"


def test_yahoo_rejects_wrong_instrument_bad_prices_and_future_times(desk):
    import pandas as pd
    req=live.Monitor(**IN)
    frame=pd.DataFrame({"Close":[123.45,123.55,123.6]},
                       index=pd.date_range(end=pd.Timestamp(OPEN_MS,unit="ms",tz="UTC"),periods=3,freq="min"))
    meta=dict(symbol="INFY.BO",exchangeName="BSE",currency="INR",instrumentType="EQUITY",
              dataGranularity="1m",regularMarketTime=frame.index[-1],regularMarketPrice=123.60)
    row=yahoo.decode(req,frame,meta,OPEN_MS)
    assert row["last"]==12360 and len(row["points"])==2
    assert row["candles"]==[]
    frame=frame.assign(Open=123.40,High=123.65,Low=123.30)
    data=yahoo.decode(req,frame,meta,OPEN_MS)
    assert data["candles"]==[[t,12340,12365,12330,c] for t,c in row["points"]]
    assert yahoo.classify(req,data,OPEN_MS)["candles"]==data["candles"]
    frame.at[frame.index[0],"Low"]=124
    invalid=yahoo.decode(req,frame,meta,OPEN_MS)
    assert yahoo.classify(req,invalid,OPEN_MS)["candles"]==[]
    for change in [dict(symbol="INFY.NS"),dict(exchangeName="NSI"),dict(currency="USD"),
                   dict(instrumentType="INDEX"),dict(regularMarketPrice=float("nan")),
                   dict(regularMarketTime=OPEN_MS//1000+10),dict(dataGranularity="5m")]:
        with pytest.raises(HTTPException):
            yahoo.decode(req,frame,meta|change,OPEN_MS)


def test_yahoo_float32_prices_and_unfilled_minutes():
    import pandas as pd
    req=live.Monitor(**(IN|dict(symbol="BOSCHLTD")))
    frame=pd.DataFrame({"Close":[58352.6484375,float("nan"),58314.6015625]},
                       index=pd.date_range(end=pd.Timestamp(OPEN_MS-60000,unit="ms",tz="UTC"),periods=3,freq="min"))
    meta=dict(symbol="BOSCHLTD.BO",exchangeName="BSE",currency="INR",instrumentType="EQUITY",
              dataGranularity="1m",regularMarketTime=OPEN_MS//1000,regularMarketPrice=58100)
    row=yahoo.decode(req,frame,meta,OPEN_MS)
    assert row["points"]==[[OPEN_MS-180000,5835265],[OPEN_MS-60000,5831460]]
    for bad in [58352.648,123.455,0,float("inf")]:
        with pytest.raises(HTTPException):
            yahoo.paise(bad)


def test_yahoo_excludes_off_session_points_and_scheduled_breaks(desk):
    from research_backend.app.markets import calendar
    req=live.Monitor(**IN)
    calendar.save(calendar.Override(venue="BSE",day="2026-12-16",breaks=[["11:20","11:25"]],
                                    reference="Fixture break",closed=False))
    row=reference_data(req)
    row["points"]=[[OPEN_MS-i*60000,10000] for i in [150,11,10,8,5,3]]
    view=yahoo.classify(req,row,OPEN_MS)
    assert view["gap_minutes"]==1
    assert view["points"]==[row["points"][i] for i in [1,4,5]]
    assert yahoo.classify(req,reference_data(req,OPEN_MS-11*60000),OPEN_MS-8*60000)["status"]=="MARKET CLOSED"


def test_yahoo_timeout_preserves_cache_without_extra_downloads(desk,monkeypatch):
    import asyncio
    from threading import Event
    req=live.Monitor(**IN)
    other=req.model_copy(update={"venue":"NSE"})
    clock=[0]
    calls=[]
    release=Event()
    def download(spec):
        calls.append(spec.venue)
        if len(calls)>2:
            release.wait(5)
        return reference_data(spec)
    monkeypatch.setattr(yahoo,"download",download)
    monkeypatch.setattr(yahoo,"monotonic",lambda:clock[0])
    monkeypatch.setattr(providers,"now",lambda:OPEN_MS)
    monkeypatch.setattr(yahoo,"REQUEST_TIMEOUT",.3)
    cache=yahoo.Cache()
    cache.read(req)
    clock[0]=10
    cache.read(other)
    clock[0]=21
    async def scenario():
        try:
            expired=await cache.reference(req)
            assert expired["error"]=="Timed out" and expired["status"]=="STALE"
            assert expired["observed"]==OPEN_MS
            assert (await cache.reference(other))["status"]=="LIVE"
            assert (await cache.reference(req))["error"]=="History busy"
        finally:
            release.set()
    asyncio.run(scenario())
    assert calls==["BSE","NSE","BSE"]


def test_yahoo_local_busy_does_not_trigger_provider_cooldown(monkeypatch):
    def busy():
        raise HTTPException(429,"Local limit")
    monkeypatch.setattr(daily_history,"yahoo_slot",busy)
    cache=yahoo.Cache()
    assert cache.read(live.Monitor(**IN))==(None,"History busy")
    assert cache.blocked_until==0
