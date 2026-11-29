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
    from scripts.decision_boundary_fixture import london_quote_control
    london_quote_control()
    fill=client.post(action,json=order)
    assert fill.is_success,fill.text
    assert fill.json()["event"]["price_units"]==110125
    close=client.post(action,json=order|dict(kind="CLOSE",sequence=2,decision_ms=decision*1000+2))
    assert close.is_success,close.text
    assert close.json()["realized_usd_units"]==53000 and close.json()["fee_units"]==0
    assert close.json()["event"]["position_units"]==0
    assert client.post(action,json=order).json()==fill.json()
    assert one("SELECT count(*) AS n FROM plan_paper_events")["n"]==2


def test_rewind_discards_only_unavailable_selections(client):
    from research_backend.app.db import transaction

    fixture, _, location, _ = open_scan(client)
    url = "/api/replay/sessions/" + location["session_id"]
    session = client.get(url).json()
    clock = session["market"]["replay_cutoffs"]
    start = fixture["start"]
    earlier = clock.index(start)
    later = clock.index(start + 180)
    selected = dict(view="comparison", time=start + 120)

    def save(position, **fields):
        response = client.post(url + "/checkpoint", json=dict(position=position, bookmarks=[earlier], **fields))
        assert response.is_success, response.text
        return response.json()

    for fields in ({}, {"selected": selected}):
        assert save(later, selected=selected)["selected"] == selected
        assert save(later)["selected"] == selected
        assert save(earlier, **fields) == {"position": earlier, "bookmarks": [earlier]}
        assert client.get(url).json()["checkpoint"] == {"position": earlier, "bookmarks": [earlier]}

    # Read a checkpoint written by a version that retained the now-hidden peer.
    with transaction() as db:
        db.execute("INSERT INTO replay_selections VALUES(?,?,?)", (location["session_id"], "comparison", start + 120))
    assert "selected" not in client.get(url).json()["checkpoint"]
    assert client.get("/api/replay/last-checkpoint").json()["decision"] == location
    assert one("SELECT count(*) AS n FROM plan_paper_events")["n"] == 0


def test_london_range_only_requires_closes_inside_window(client):
    from datetime import date, datetime, time
    from research_backend.app.london_setup import LONDON
    from research_backend.app.main import store_replay

    for day in (date(2026, 1, 15), date(2026, 7, 15)):
        start = int(datetime.combine(day, time(10), LONDON).timestamp())
        cutoff = start + 16 * 60
        for omit, expected in ((None, "NO_SETUP"), (14, "NO_SETUP"), (13, "UNAVAILABLE")):
            bars = [dict(time=start + minute * 60, open=1.1, high=1.1, low=1.1, close=1.1)
                    for minute in range(-180, 16) if minute != omit]
            market = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED", price_basis="BID",
                          feed_id="test", candles=bars, partitions=[{"id":"test"}], replay_cutoffs=[cutoff])
            session = store_replay("EURUSD", "M1", "DUKASCOPY_SAVED", {}, market,
                                   {"comparison": dict(market, symbol="GBPUSD")})
            response = client.get("/api/replay/sessions/" + session["id"] + "/london-range",
                                  params=dict(first=day.isoformat(), last=day.isoformat(), cutoff=cutoff))
            assert response.is_success, response.text
            row = response.json()["days"][0]
            assert row["state"] == expected
            gaps = [] if omit is None else [start + omit * 60]
            assert row["missing"] == {"EURUSD": gaps, "GBPUSD": gaps}
