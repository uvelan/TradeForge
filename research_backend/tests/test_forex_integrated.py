"""Controlled archived candles and genuine route/storage contracts."""
from scripts.decision_boundary_fixture import london
from research_backend.app.db import one


def open_scan(client):
    fixture = london()
    key = one("SELECT event_key FROM smt_event_history WHERE status='SMT_CONFIRMED'")["event_key"]
    ref = {"event_key":key,"status":"SMT_CONFIRMED"}
    exact = client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="DUKASCOPY_SAVED",timeframe="M15",signal_reference=ref))
    assert exact.status_code == 201, exact.text
    url = "/api/replay/sessions/"+exact.json()["id"]+"/london-workspace"
    response=client.post(url)
    assert response.status_code==200,response.text
    assert client.post(url).json()==response.json()
    return fixture,exact.json(),response.json(),ref


def test_scan_to_minute_archive_range_and_resume(client):
    fixture,exact,location,ref=open_scan(client)
    start=fixture["start"]
    url="/api/replay/sessions/"+location["session_id"]
    session=client.get(url).json()
    assert session["request"]["london_origin"]==dict(cutoff=start,signal_reference=ref,session_id=exact["id"])
    assert location["view"]=="primary" and location["time"]==start-60
    for lane,symbol in ((session["market"],"EURUSD"),(session["views"]["comparison"],"GBPUSD")):
        assert {k:lane["partitions"][0][k] for k in ("id","sha256")}==fixture["pins"][symbol]
    assert client.get("/api/replay/last-checkpoint").json() is None
    result=client.post(url+"/checkpoint",json=dict(position=location["position"],bookmarks=[],selected=dict(view="primary",time=start-60)))
    assert result.is_success,result.text
    assert client.get("/api/replay/last-checkpoint").json()["decision"]==location
    day=dict(first="2026-01-14",last="2026-01-15",cutoff=session["market"]["replay_cutoffs"][-1])
    response=client.get(url+"/london-range",params=day)
    assert response.is_success,response.text
    report=response.json()
    assert client.get(url+"/london-range",params=day).json()==report
    assert [d["state"] for d in report["days"]]==["UNAVAILABLE","MATCHED"]
    assert report["days"][1]["missing"]["EURUSD"]
    assert client.get(url+"/london-range",params=day|{"cutoff":start}).status_code==422
    assert one("SELECT count(*) AS n FROM plan_paper_events")["n"]==0


def test_london_paper_separates_chart_and_quote_evidence(client,plan):
    import base64
    import lzma
    import struct
    from datetime import UTC, datetime
    from research_backend.app.historical_import import import_bi5
    from test_chart_snapshot_lanes import png_bytes
    fixture,_,location,ref=open_scan(client)
    start=fixture["start"]
    url="/api/replay/sessions/"+location["session_id"]
    session=client.get(url).json()
    clock=session["market"]["replay_cutoffs"]
    decision=start+180
    bookmark=location|dict(time=start+120,position=clock.index(decision))
    capture=client.post("/api/chart-snapshots",json=dict(source="DUKASCOPY_SAVED",symbol="EURUSD",timeframe="M1",
        png=base64.b64encode(png_bytes()).decode(),cutoff=decision,decision_replay=bookmark,replay_lanes=["primary","comparison"]))
    assert capture.status_code==201,capture.text
    planned=plan|dict(timeframe="M1",strategy="London CISD v1",entry="1.10125",stop="1.10025",target="1.10325",
                      snapshot_id=capture.json()["id"],signal_reference=ref)
    trade=client.post("/api/trades",json=planned)
    assert trade.status_code==201,trade.text
    action="/api/paper/plans/"+trade.json()["id"]+"/actions"
    order=dict(kind="ENTRY",sequence=1,version=1,quantity_eur=1000,decision_ms=decision*1000)
    assert client.post(action,json=order).status_code==409
    assert one("SELECT count(*) AS n FROM plan_paper_events")["n"]==0
    quotes=[(179990,110124,110122),(180001,110125,110123),(180500,110180,110178),(180999,110190,110188)]
    payload=lzma.compress(b"".join(struct.pack(">IIIff",ms,ask,bid,1,1) for ms,ask,bid in quotes))
    import_bi5(payload,"EURUSD",datetime.fromtimestamp(start,UTC),10)
    fill=client.post(action,json=order)
    assert fill.is_success,fill.text
    assert fill.json()["event"]["price_units"]==110125
    close=client.post(action,json=order|dict(kind="CLOSE",sequence=2,decision_ms=decision*1000+2))
    assert close.is_success,close.text
    assert close.json()["realized_usd_units"]==53000 and close.json()["fee_units"]==0
    assert close.json()["event"]["position_units"]==0
    assert client.post(action,json=order).json()==fill.json()
    assert one("SELECT count(*) AS n FROM plan_paper_events")["n"]==2
