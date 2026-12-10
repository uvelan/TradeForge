"""Controlled MT5 adapters. No connected terminal or broker orders."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import json
import sys
import pytest

from research_backend.app import indicator_history, indicator_routes, market, midnight_live
from research_backend.app.db import one, transaction

FEED = "mt5:MetaQuotes-Demo"
LIVE = "/api/indicators/smt"
LEFT = [10, 11, 14, 11, 10, 11, 16, 11, 10, 11]
RIGHT = [22, 24, 29, 24, 22, 24, 27, 24, 22, 24]
RULES = dict(period=2, alignment_bars=0, primary_symbol="EURUSD", comparison_symbol="GBPUSD", timeframe="M1")


def stamp(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp())


def clock(t):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(t, tz)
    return Clock


def bar(t, x):
    return dict(time=t, open=x, close=x, high=x+.01, low=x-.01)


def paired(t, feed=FEED):
    def read(symbol, timeframe, limit, *, provenance, **kwargs):
        provenance.update(feed_id=feed, price_basis="BID")
        return [bar(t-600+i*60, x) for i,x in enumerate(LEFT if symbol=="EURUSD" else RIGHT)]
    return read


@pytest.mark.parametrize("day,offset,feed", [("2026-12-09",2,FEED),("2026-06-09",3,FEED),("2026-12-09",0,"mt5:unknown")])
def test_live_capture_and_durable_clock(client, monkeypatch, day, offset, feed):
    close = stamp(day+"T10:30")
    native = close+offset*3600
    monkeypatch.setattr(indicator_routes,"datetime",clock(close+4))
    monkeypatch.setattr(indicator_routes,"mt5_live_feed_id",lambda:feed)
    monkeypatch.setattr(indicator_routes,"mt5_rates",paired(native,feed))
    payload = RULES | dict(alert_after=close-60,available_through=native)
    result=client.post(LIVE+"/live",json=payload).json()
    a, = result["alerts"]
    assert a["confirmation_bar_time"] == native-60
    assert a.get("confirmed_at_utc") == (close if feed==FEED else None)
    assert a["observed_at_utc"] == a["alert_recorded_at"] == close+4
    assert a["available_at"] == (close if feed==FEED else None)
    assert a["confirmed_at"] == native
    assert a["clock_domain"] == "MT5_BROKER_LABEL"
    assert client.post(LIVE+"/live",json=payload).json()["alerts"] == []
    saved, = client.get(LIVE+"/alerts").json()
    assert saved["event_key"] == a["event_key"] and saved["confirmed_at_utc"] == a["confirmed_at_utc"]
    if feed!=FEED:
        return
    # A previously stored receipt must be projected on read, without rewriting its bytes.
    with transaction() as db:
        old = json.loads(db.execute("select payload from smt_alerts").fetchone()[0])
        for k in ("clock_domain","confirmed_at_utc","observed_at_utc","available_at","confirmation_bar_time"):
            old.pop(k,None)
        old["event_key"] = "0"*64
        old.pop("chart_times_utc", None)
        raw = json.dumps(old)
        db.execute("insert into smt_alerts values (?,?,?,?)", (old["event_key"],"legacy",native,raw))
    legacy = next(e for e in client.get(LIVE+"/alerts").json() if e["event_key"] == old["event_key"])
    assert legacy["confirmed_at_utc"] == close and legacy["observed_at_utc"] == close+4
    assert one("select payload from smt_alerts where scope_key='legacy'")["payload"] == raw
    results = client.get("/api/indicators/signals",params={"start":close,"end":close+1,"as_of":close+4}).json()
    assert [e["event_key"] for e in results["items"]] == [a["event_key"]]
    assert client.get("/api/indicators/signals",params={"start":native,"end":native+1}).json()["total"] == 0


@pytest.mark.parametrize("day,utc_hour,offset", [("2026-12-09",5,2),("2026-06-09",4,3),("2026-03-18",4,2),("2026-10-28",4,2)])
def test_midnight_cropped_route(client, monkeypatch,day,utc_hour,offset):
    t=stamp(f"{day}T{utc_hour:02}:00")
    start=t+offset*3600
    opening=bar(start,1.23450)
    later=bar(start+600,1.235)
    meta=dict(feed_id=FEED,price_basis="BID")
    history=[opening]
    def read(symbol,frame,left,right,provenance):
        assert (left,right)==(start,start+60)
        provenance.update(meta)
        return history
    monkeypatch.setattr(indicator_history,"mt5_reference_candles",read)
    monkeypatch.setattr(indicator_history,"datetime",clock(t+900))
    def run(bars,cutoff):
        resp=client.post("/api/indicators/evaluate",json=dict(source="MT5",symbol="GBPUSD",timeframe="M1",
            cutoff=cutoff,load_reference=True,feed_id=FEED,price_basis="BID",indicators=[dict(id="midnight_open")],candles=bars))
        assert resp.status_code==200,resp.text
        return resp.json()["results"][0]["series"]["NY midnight open"]
    expected=dict(time=start+600,available_at=t+660,value=1.23450,status="confirmed",reference_start=start)
    assert run([opening,later],t+900)[-1]==expected
    assert run([later],t+900)==[expected]
    assert run([opening],t+59)==[]
    assert run([opening],t+60)[0]["available_at"]==t+60
    monkeypatch.setattr(indicator_history,"datetime",clock(t+86400))
    assert run([later],t+900)==[expected]
    history[0]=dict(opening,available_at=t+901)
    assert run([later],t+900)==[]
    assert run([later],t+901)[0]["available_at"]==t+901
    history.clear()
    assert run([later],t+900)==[]
    history.append(opening)
    for bad in ({"feed_id":"mt5:other"},{"price_basis":"LAST_TRADE"}):
        meta.update(feed_id=FEED,price_basis="BID");meta.update(bad)
        assert run([later],t+900)==[]


@pytest.mark.parametrize("label,utc,reason", [("2026-10-25T03:30","2026-10-25T01:30","AMBIGUOUS"),
                                             ("2026-03-29T03:30","2026-03-29T01:30","NONEXISTENT")])
def test_uncertain_quote_rejected_by_both_routes(client,monkeypatch,label,utc,reason):
    tick=SimpleNamespace(time_msc=stamp(label)*1000+123,bid=1.23,ask=1.24)
    mt=SimpleNamespace(initialize=lambda **kw:True, terminal_info=lambda:SimpleNamespace(connected=True),
                       symbol_select=lambda *_:True,account_info=lambda:SimpleNamespace(server="MetaQuotes-Demo"),
                       symbol_info_tick=lambda _:tick)
    monkeypatch.setitem(sys.modules,"MetaTrader5",mt)
    for mod in (market,midnight_live):
        monkeypatch.setattr(mod,"datetime",clock(stamp(utc)+.123))
    response=client.get("/api/market/quote",params={"source":"MT5","symbol":"GBPUSD"})
    assert response.status_code==503 and reason in response.text, response.text
    with pytest.raises(RuntimeError,match=reason):
        midnight_live.snapshot("GBPUSD")


@pytest.mark.parametrize("day,offset",[("2026-12-09",2),("2026-06-09",3)])
def test_valid_quote_precision_and_thresholds(day,offset):
    t=stamp(day+"T10:30")
    quote=SimpleNamespace(time_msc=(t+offset*3600)*1000+789,bid=1.23,ask=1.24)
    actual=datetime.fromtimestamp(t+.789,UTC)
    for age,stale in [(-5.001,True),(-5,False),(30,False),(30.001,True)]:
        result=market.tick_quote("GBPUSD",quote,"MetaQuotes-Demo",actual+timedelta(seconds=age))
        assert result["stale"] is stale and not result["synthetic"]
        assert datetime.fromisoformat(result["as_of"])==actual


def test_other_server_retains_epoch_semantics():
    label = stamp("2026-10-25T03:30")
    tick = SimpleNamespace(time_msc=label*1000+333,bid=1.23,ask=1.24)
    observed = datetime.fromtimestamp(label+.333,UTC)
    result = market.tick_quote("GBPUSD",tick,"Other-Server",observed)
    assert result["as_of"] == observed.isoformat() and result["stale"] is False
