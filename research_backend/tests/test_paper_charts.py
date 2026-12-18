"""Isolated four-slot chart proof, without providers or an application lifespan."""
import json
import os
from pathlib import Path
import subprocess
import sys

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, event_store, paper_charts, paper_runtime, paper_session, paper_chart_history
from research_backend.app.markets import providers, stream_plan, stream_store
from research_backend.tests.test_paper_runtime import prepare, refresh, change


def request(**params):
    return paper_charts.charts(**params)


def lane(body, symbol):
    return next(x for x in body["lanes"] if x["symbol"] == symbol)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"bridge.db")
    db.initialize()
    for name in ("env","client","read"):
        monkeypatch.setattr(providers,name,lambda *a,**k: pytest.fail("Provider accessed"))
    yield
    for table in ("market_ticket","market_ticket_event","market_capture","desk_forward","market_quote"):
        assert not db.rows("SELECT * FROM "+table)


def test_off_and_synthetic_examples_do_not_create_an_account(desk, monkeypatch):
    assert request()["lanes"] == []
    app = FastAPI()
    app.include_router(paper_charts.router)
    with TestClient(app) as client, monkeypatch.context() as scoped:
        scoped.setattr(db, "transaction", lambda: pytest.fail("Synthetic chart accessed storage"))
        demo = client.get("/paper-charts?demo=true").json()
        assert demo["mode"] == "SYNTHETIC" and demo["order_authority"] is False
        assert [l["status"] for l in demo["lanes"]] == ["CLOSED","OPEN","REDUCED","BLOCKED"]
        assert lane(demo,"GBPUSD")["quantity"] == -1000
        assert lane(demo,"SYNTH")["quantity"] == 5
        assert demo == request(demo=True)
        assert request(demo=True,after=demo["cursor"])["events"] == []
        cut = demo["events"][0]["receipt"]
        prior = client.get("/paper-charts", params=dict(demo=True,receipt=cut)).json()
        for start, end in zip(prior["lanes"],demo["lanes"],strict=True):
            assert start["bars"][:12] == end["bars"][:12]
            assert any(b["bid"]["open"] != b["bid"]["close"] for b in end["bars"])
            for b in end["bars"]:
                for side in ("bid","ask"):
                    values = b[side]
                    assert values["low"] <= min(values["open"],values["close"]) <= max(
                        values["open"],values["close"]) <= values["high"]
        assert next(m for m in demo["events"] if m["stage"]=="TARGET")["price"] == 110426
        assert next(m for m in demo["events"] if m["stage"]=="CLOSED")["price"] == 110434
        assert prior["view"] == "REPLAY" and all(not l["wins"] and not l["quantity"] for l in prior["lanes"])
        assert all(m["stage"] not in ("OPEN","REDUCED","CLOSED") for m in prior["events"])
        assert client.get("/paper-charts",params=dict(after=cut,receipt=cut)).status_code == 422
        assert client.post("/paper-charts",json={}).status_code == 405
        assert client.get("/paper-charts?receipt=invalid").status_code == 422


def test_disconnect_fill_close_then_recover_both_pools_once(desk, monkeypatch):
    s = prepare(monkeypatch, ("EURUSD","GBPUSD","NSE","BSE"))
    refresh(s)
    first = request()
    assert first["mode"] == "PAPER" and first["state"] == "RUNNING" and not first["order_authority"]
    assert len(first["lanes"]) == 4
    assert sum(x["status"] == "RESERVED" for x in first["lanes"]) == 3
    held = lane(first,"EURUSD")
    assert held["quantity"] == 0 and held["planned_rr_bps"] == 30000 > held["effective_rr_bps"]
    assert held["zones"] and held["open_risk"] > 0 and held["fresh"]
    s.tick()
    refresh(s)
    s.tick(dict(s.prices, EURUSD=110500))
    refresh(s)
    # No chart client was attached between the original reservation and close.
    before = db.one("SELECT count(*) n FROM desk_report")
    resumed = request(after=first["cursor"])
    assert resumed["view"] == "RESUME"
    assert [m["stage"] for m in resumed["events"] if m["symbol"]=="EURUSD"] == ["OPEN","CLOSED","WIN_LOCK"]
    assert request(after=resumed["cursor"])["events"] == []
    restored = request()
    # Reopen in a clean interpreter against the disposable database. Do not
    # initialize an API lifespan, start the worker or use an operator profile.
    child = subprocess.run([sys.executable, "-B", "-c",
        "import json,sys;sys.modules['MetaTrader5']=None;from pathlib import Path;"
        "from research_backend.app import db,paper_charts;db.DATABASE=Path(sys.argv[1]);"
        "paper_charts.providers.now=lambda:int(sys.argv[2]);"
        "print(json.dumps(paper_charts.charts(after=sys.argv[3])))",
        str(db.DATABASE), str(s.now), first["cursor"]], capture_output=True, check=True, text=True,
        cwd=Path(__file__).resolve().parents[2], timeout=45,
        env=dict(os.environ, TRADEFORGE_STORAGE=str(db.DATABASE.parent), TRADEFORGE_DATA_DIR=str(db.DATABASE.parent)))
    assert json.loads(child.stdout) == resumed
    assert first["events"]+resumed["events"] == restored["events"]
    assert restored["lanes"] == resumed["lanes"]
    assert request(after="e"*64) == restored
    assert len({m["id"] for m in restored["events"]}) == len(restored["events"])
    closed = lane(restored,"EURUSD")
    assert closed["wins"] == closed["targets"] == 1 and closed["realized"] > 0
    assert closed["quantity"] == closed["open_risk"] == 0
    assert {"SETUP","ZONE","PROPOSAL","RESERVED","STOP","TARGET","OPEN","CLOSED","WIN_LOCK"} <= {
        m["stage"] for m in closed["markers"]}
    opened = next(m for m in closed["markers"] if m["stage"] == "OPEN")
    assert opened["deliveries"][0] == dict(channel="INBOX",state="DELIVERED")
    context = next(e for e in event_store.page(limit=500)["items"] if e["stage"]=="PAPER_CLOSED")
    context_events = request(event=context["key"])["events"]
    assert [m["stage"] for m in context_events if m["event_key"]==context["key"]] == ["CLOSED"]
    prior = request(event=opened["event_key"])
    assert prior == request(receipt=opened["receipt"])
    assert prior["cursor"] is None and prior["view"] == prior["state"] == "REPLAY"
    pos = lane(prior,"EURUSD")
    assert pos["quantity"] == 1000 and pos["wins"] == 0 and pos["realized"] < 0
    assert pos["unrealized"] < 0 and pos["open_risk"] > 0 and pos["entry"] == opened["price"]
    assert all(m["stage"] not in ("CLOSED","WIN_LOCK") for m in prior["events"])
    assert all(b["start_ms"] <= prior["at_ms"] and (not b["closed"] or b["end_ms"] <= prior["at_ms"])
               for tile in prior["lanes"] for b in tile["bars"])
    assert before == db.one("SELECT count(*) n FROM desk_report")
    assert all(key not in json.dumps(restored) for key in ("source_id","mapping_version",".demo","portfolio","1"*32))


def test_same_clock_revision_cannot_change_a_prior_quote_or_candle(desk, monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    held = request()["lanes"][0]
    cut = request(receipt=held["receipt"])
    s.append([(s.now,{"AUDUSD":111000})])
    revised = request()["lanes"][0]
    assert revised["bid"] == 111000 and not revised["fresh"]
    assert request(receipt=held["receipt"]) == cut
    assert cut["lanes"][0]["bid"] != 111000
    assert cut["lanes"][0]["bars"][-1]["bid"]["close"] == held["bid"]


def test_no_price_extrapolation_when_quote_is_stale_or_owner_released(desk, monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    refresh(s)
    opened = request()["lanes"][0]
    s.now += 10001
    stale = request()["lanes"][0]
    assert not stale["fresh"] and stale["age_ms"] == 10001
    assert stale["open_risk"] is stale["unrealized"] is None
    assert stale["bars"] == opened["bars"]
    s.tick()
    for stream,(generation,_) in s.books.items():
        stream_store.release(stream,"1"*32,generation)
    assert not request()["lanes"][0]["fresh"]


def test_delivery_receipt_cannot_arrive_in_earlier_replay(desk, monkeypatch):
    prefs = event_store.get_preferences()
    event_store.save_preferences(event_store.Preferences(**dict(prefs,desktop=True,stages=["OPEN"])))
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    refresh(s)
    def opened(response):
        return next(m for m in response["events"] if m["stage"] == "OPEN")
    before = opened(request())
    job = event_store.claim("DESKTOP")
    assert job and job["event"]["key"] == before["event_key"]
    assert event_store.complete("DESKTOP",job["token"],True)["state"] == "DELIVERED"
    after = opened(request())
    assert after["id"] == before["id"]
    assert after["deliveries"][1] == dict(channel="DESKTOP",state="DELIVERED")
    assert opened(request(event=before["event_key"]))["deliveries"][1] == dict(channel="DESKTOP",state="QUEUED")


def test_favorable_fill_changes_reward_and_late_inside_gap_cannot_mark_position(desk, monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    reserved = request()["lanes"][0]
    s.tick({"AUDUSD":s.prices["AUDUSD"]-10})
    refresh(s)
    entered = request()["lanes"][0]
    assert entered["entry"] == reserved["entry"]-10
    assert entered["planned_rr_bps"] == 310*10000//90
    assert entered["effective_rr_bps"] > reserved["effective_rr_bps"]
    assert request(receipt=reserved["receipt"])["lanes"][0]["entry"] == reserved["entry"]
    stream, (gen, cursor) = next(iter(s.books.items()))
    s.now += 500
    base = dict(identity=s.ids["AUDUSD"], received_ms=s.now, source_id="a"*64, ordinal=0)
    missing = dict(base, kind="GAP", reason="RECONNECT", start_ms=cursor, end_ms=s.now, observed_ms=cursor)
    late = dict(base, kind="QUOTE", bid=110030, ask=110035, observed_ms=s.now-1)
    stream_store.append(stream,"1"*32,gen,expected_cursor=cursor,cursor=s.now,rows=[missing,late])
    tile = request()["lanes"][0]
    assert tile["age_ms"] == 1 and not tile["fresh"]
    assert tile["open_risk"] is tile["unrealized"] is None


def test_profile_and_plan_stop_leave_last_verified_prices_visibly_stale(desk, monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    initial = request()["lanes"][0]
    with monkeypatch.context() as scoped:
        scoped.setattr(stream_plan,"_profile",lambda: "different")
        assert not request()["lanes"][0]["fresh"]
    stream_plan.change(stream_plan.Change(action="STOP", revision=stream_plan.current()["revision"]))
    refresh(s)
    refresh(s)
    stopped = request()["lanes"][0]
    assert not stopped["fresh"] and stopped["bars"] == initial["bars"]


def test_quiet_pool_cannot_resume_across_other_pools_missing_history(desk, monkeypatch):
    s = prepare(monkeypatch, ("EURUSD","NSE"))
    refresh(s)
    s.tick()
    refresh(s)
    s.tick()
    refresh(s)
    initial = request()
    monkeypatch.setattr(paper_chart_history,"DEPTH",2)
    cash = next(g["stream_id"] for g in s.groups if g["venue"]=="NSE")
    paper_runtime.tick({cash:s.owners[cash]})
    s.tick()
    refresh(s)
    refresh(s)
    recovered = request(after=initial["cursor"])
    assert recovered["view"] == "SNAPSHOT" and len(recovered["lanes"]) == 2
    assert request(after=recovered["cursor"])["events"] == []


def test_expired_scope_unknown_event_and_tampered_run_fail_closed(desk, monkeypatch):
    s = prepare(monkeypatch, ("AUDUSD","NZDUSD"))
    refresh(s)
    original = request()
    change("PAUSE")
    change("REBIND",s,["AUDUSD"])
    assert request(after=original["cursor"])["view"] == "SNAPSHOT"
    for params in (dict(receipt=original["events"][0]["receipt"]), dict(event="c"*64)):
        with pytest.raises(HTTPException) as error:
            request(**params)
        assert error.value.status_code == 409
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload='broken' WHERE key=?",(paper_session.PREFIX+paper_session.SUPERVISED[0],))
    with pytest.raises(HTTPException) as error:
        request()
    assert error.value.status_code == 409
