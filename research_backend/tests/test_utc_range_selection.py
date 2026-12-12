"""Public UTC form contract over controlled candles and receipt schedules."""
import base64
import json

import pytest

from research_backend.app import main, saved_history, storage
from test_same_day_replay import CLOSE, FEED, URL, clock, iso, partition, png_bytes, stamp


@pytest.mark.parametrize("provider,close,offset,decoy", [
    ("MT5", CLOSE, 7200, False), ("MT5", CLOSE, 7200, True),
    ("MT5", stamp("2026-06-11T10:30"), 10800, True), ("DUKASCOPY", CLOSE, 0, False)])
def test_operator_utc_selection(client, plan, monkeypatch, provider, close, offset, decoy):
    for module in (main, saved_history):
        monkeypatch.setattr(module, "datetime", clock(close+60))
    bars = partition(close, offset, provider)
    if decoy:
        earlier = [{**bar, "time":bar["time"]-offset, "available_at":bar["available_at"]-offset,
                    **{k:bar[k]+50 for k in ("open","high","low","close")}} for bar in bars]
        storage.write_partition(provider, FEED, "EURUSD", "candles", "M1", "BID", earlier)
    params = dict(symbol="EURUSD",timeframe="M1",source=provider+"_SAVED",
                  start=close-600,end=close+60,range_domain="UTC")
    load = client.get("/api/market/candles",params=params)
    quick = client.post(URL,json=params)
    freeze = client.post(URL,json=params|dict(window_bars=5000))
    report = dict(inputs=params,native=[bars[0]["time"],bars[-1]["available_at"]],decoy=decoy,
                  capture_utc=close+60,status=[r.status_code for r in (load,quick,freeze)])
    if freeze.is_success:
        session = freeze.json()
        market = session["market"]
        native = market["replay_cutoffs"][-1]
        utc = market.get("replay_cutoffs_utc",market["replay_cutoffs"])[-1]
        report.update(partitions=market["partitions"],selected=market["candles"],cutoff=utc)
        body = dict(symbol="EURUSD",timeframe="M1",source=params["source"],cutoff=utc,
                    decision_replay=dict(session_id=session["id"],position=len(market["replay_cutoffs"])-1,
                                         view="primary",time=market["candles"][-1]["time"]),
                    replay_lanes=["primary"],png=base64.b64encode(png_bytes()).decode())
        if provider=="MT5":
            body.update(chart_cutoff_native=native,clock_replay_session_id=session["id"])
        snap=client.post("/api/chart-snapshots",json=body)
        assert snap.status_code==201,snap.text
        trade=client.post("/api/trades",json=plan|dict(timeframe="M1",snapshot_id=snap.json()["id"],knowledge_cutoff_utc=iso(utc)))
        assert trade.status_code==201,trade.text
        tid=trade.json()["id"]
        assert client.post("/api/trades/"+tid+"/decline",json=dict(reason="Controlled UTC selection")).is_success
        report.update(snapshot=snap.json(),plan=client.get("/api/trades/"+tid).json(),
                      blind=client.get("/api/learning/reviews/"+tid+"/1").json())
    print("UTC_RANGE",json.dumps(report))
    assert report["status"]==[200,201,201]
    for result in (load.json(), quick.json()["market"], freeze.json()["market"]):
        assert [{k:b[k] for k in ("time","open","high","low","close")} for b in result["candles"]] == [
            {k:b[k] for k in ("time","open","high","low","close")} for b in bars]
    assert report["cutoff"]==close+60
    assert [b["time"] for b in report["blind"]["prompt"]["lanes"][0]["bars"]]==[b["time"] for b in bars]


@pytest.mark.parametrize("elapsed,count",[(59,9),(60,10)])
def test_capture_with_native_bounds(client, monkeypatch, elapsed, count):
    bars=partition(CLOSE,7200)
    for module in (main,saved_history):
        monkeypatch.setattr(module,"datetime",clock(CLOSE+elapsed))
    base=dict(symbol="EURUSD",timeframe="M1",source="MT5_SAVED")
    bounds=dict(start=bars[0]["time"],end=bars[-1]["available_at"])
    replies=[]
    for params in (base,base|bounds,base|bounds|dict(window_bars=5000),base|dict(start=bounds["end"]+60,end=bounds["end"]+180)):
        r=client.post(URL,json=params)
        replies.append(dict(request=params,status=r.status_code,result=r.json()["market"] if r.is_success else r.json()))
    print("NATIVE_BOUND",json.dumps(dict(capture_utc=CLOSE+elapsed,replies=replies)))
    for reply in replies[:3]:
        assert reply["status"]==201
        assert [b["time"] for b in reply["result"]["candles"]]==[b["time"] for b in bars[:count]]
    assert replies[-1]["status"] in (404,409,422)


def test_utc_selection_requires_documented_mt5_clock(client, monkeypatch):
    for module in (main,saved_history):
        monkeypatch.setattr(module,"datetime",clock(CLOSE+60))
    storage.write_partition("MT5","mt5-undocumented","EURUSD","candles","M1","BID",
                            [dict(time=CLOSE-60,open=16,high=17,low=15,close=16)])
    request=dict(symbol="EURUSD",timeframe="M1",source="MT5_SAVED",range_domain="UTC",start=CLOSE-600,end=CLOSE+60)
    for response in (client.get("/api/market/candles",params=request),client.post(URL,json=request),
                     client.post(URL,json=request|dict(window_bars=5000))):
        assert response.status_code==409
        assert "undocumented MT5 feed" in response.json()["detail"]


def test_operator_utc_quick_keeps_request_end_when_capture_is_later(client,monkeypatch):
    bars=partition(CLOSE,7200)
    for module in (main,saved_history):
        monkeypatch.setattr(module,"datetime",clock(CLOSE+3600))
    start=bars[0]["time"]-7200
    for end,count in ((start+480,8),(start+600,9),(start+660,10)):
        r=client.post(URL,json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",start=start,end=end,range_domain="UTC"))
        assert r.status_code==201,r.text
        assert [b["time"] for b in r.json()["market"]["candles"]]==[b["time"] for b in bars[:count]]


@pytest.mark.parametrize("provider,offset",[("MT5",7200),("DUKASCOPY",0)])
@pytest.mark.parametrize("start,end,now,prices",[
    (0,600,4200,[16]), (0,660,4200,[16,17]), (0,720,4200,[16,17]),
    (0,900,4200,[16,17,18]), (0,900,659,[16]), (0,900,660,[16,17]),
    (60,660,4200,[17]), (0,240,4200,[]), (600,900,500,[])])
def test_exact_m5_deadline(client,monkeypatch,provider,offset,start,end,now,prices):
    origin=CLOSE-600
    for mod in (main,saved_history):
        monkeypatch.setattr(mod,"datetime",clock(origin+now))
    bars=[dict(time=origin+offset+i*300,open=16+i,high=17+i,low=15+i,close=16+i,
               available_at=origin+offset+t) for i,t in enumerate([300,660,900])]
    pin=storage.write_partition(provider,FEED if offset else "dukascopy-bi5-v2","EURUSD","candles","M5","BID",bars)
    params=dict(symbol="EURUSD",source=provider+"_SAVED",timeframe="M5",range_domain="UTC",start=origin+start,end=origin+end)
    responses=[client.get("/api/market/candles",params=params),client.post(URL,json=params),client.post(URL,json=params|dict(window_bars=5000))]
    for r in responses:
        if not prices:
            assert r.status_code in (404,409,422)
            continue
        assert r.is_success,r.text
        pane=r.json().get("market",r.json())
        assert pane["partitions"][0]["id"]==pin["id"]
        assert [b["open"] for b in pane["candles"]]==prices
        for b in pane["candles"]:
            expected=bars[int(b["open"])-16]
            assert all(b[k]==v for k,v in expected.items())
