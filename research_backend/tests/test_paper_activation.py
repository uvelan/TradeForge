"""Disposable supervised bridge, real validator, isolated substitute for the 150-day archive."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from test_activation_rules import make_pass
from test_paper_runtime import isolated,prepare,refresh,renew,change
from research_backend.app import db, event_store, paper_activation as act, paper_desk as desk
from research_backend.app import paper_runtime as runtime, paper_ledger as ledger, paper_session, walk_review as review
from research_backend.app import study_evidence as store
from research_backend.app.markets import routes, instrument_registry as registry


def snapshot():
    return act.snapshot("WAITING")


def enable():
    return act.change(act.Change(action="ENABLE",revision=snapshot()["revision"]))


def eligible(sim,monkeypatch,*,matched=True,aged=False):
    # Only replace the already-tested archive replay. A synthetic example cannot enter through a route.
    doc,plan = make_pass("FX",first="2025-07-07T04:30:00+00:00")
    stamp = sim.now-(7*3600000 if aged else 0)
    doc["at_ms"] = doc["report"]["as_of_ms"] = stamp
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        data = desk.settings(conn)
        view = runtime._candidates(conn,data,sim.owners)[0][plan["identity"]]
        book,config = runtime._book(conn,desk.FX,data)
        plan.update(implementation=review.implementation(),settings=review._settings(conn,data),
                    controls=data["revision"],terms=review._terms(config.model_dump()),
                    signature=act._signature(view,config.lanes[0],config))
        doc["audit"].update(head=book.head,controls=data["revision"])
        doc["protocol"] = store.append(conn,review.REGISTER,plan["registered_ms"],plan)
        key = store.append(conn,review.KIND,stamp,doc)
        store.point(conn,review.KIND+doc["protocol"],key)
    def verified(conn,item):
        assert item==key
        return store.one(conn,review.KIND,item),matched
    with monkeypatch.context() as patch:
        patch.setattr(review,"replay",verified)
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(lambda _:act.advance(),range(2)))==1
    assert not act.advance()
    return key


def tomorrow(s,prices):
    start = int(datetime.fromisoformat("2026-02-05T05:00:00Z").timestamp()*1000)
    s.now = start
    item = registry.pinned(s.config.registry_id)["instruments"][0]
    registry.register(registry.Registration(day="2026-02-05",instruments=[
        {k:item[k] for k in registry.Declaration.model_fields}]))
    renew(s,start,prices)


def test_stage_once_restart_apply_at_next_session_and_rollback_open_trade(monkeypatch):
    s = prepare(monkeypatch)
    previous = enable()
    key = eligible(s,monkeypatch)
    staged, = snapshot()["current"]
    assert staged["action"]=="STAGED" and staged["report"]==key
    assert refresh(s)[0]["status"]=="RESERVED"
    assert snapshot()["current"]==[staged]
    s.tick()
    assert refresh(s)[0]["status"]=="OPEN"
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"]==1
    db.initialize()
    assert snapshot()["current"]==[staged]
    tomorrow(s,[110000,110020,110041])
    s.prices = {"AUDUSD":110040}
    s.tick()
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _:runtime.tick(s.owners),range(2)))
    current = snapshot()
    active, = current["current"]
    assert active["action"]=="ACTIVATED" and active["session"]>staged["session"]
    assert [x["action"] for x in current["items"]]==["ACTIVATED","STAGED"]
    identity = active["identity"]
    slot = paper_session.latest(desk.FX)["slots"][identity]
    assert slot["entry_filter"]["receipt"]==active["id"] and slot["reservation"]
    s.tick()
    assert refresh(s)[0]["status"]=="OPEN"
    before = ledger.audit(desk.FX)
    db.initialize()
    with pytest.raises(HTTPException):
        act.change(act.Change(action="ROLLBACK",revision=previous,identity=identity))
    req = act.Change(action="ROLLBACK",revision=current["revision"],identity=identity)
    act.change(req)
    with pytest.raises(HTTPException):
        act.change(req)
    after = snapshot()
    assert after["enabled"] and not after["current"]
    assert after["items"][0]["to_rule"]==staged["from_rule"]
    assert after["items"][0]["from_rule"]==active["to_rule"]
    assert ledger.audit(desk.FX)==before
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"]==1
    events = [e["stage"] for e in event_store.page()["items"]]
    for name in ("FILTER_STAGED","FILTER_ACTIVATED","FILTER_ROLLED_BACK"):
        assert events.count(name)==1


def test_filter_can_only_suppress_a_signal(monkeypatch):
    s = prepare(monkeypatch)
    enable()
    eligible(s,monkeypatch)
    tomorrow(s,[110000,110010,110015])
    lane = refresh(s)[0]
    assert lane["status"]=="BLOCKED" and lane["reason"]=="MOVE_FILTER" and lane["attempts"]==0
    assert not ledger.audit(desk.FX)["pending"]
    assert snapshot()["current"][0]["action"]=="ACTIVATED"
    saved = snapshot()
    refresh(s)
    assert snapshot()==saved
    act.change(act.Change(action="DISABLE",revision=saved["revision"]))
    assert not snapshot()["current"] and not snapshot()["enabled"]
    assert not ledger.audit(desk.FX)["pending"]


@pytest.mark.parametrize("enabled,matched,aged,reason",[
    (False,True,False,"DISABLED"),(True,None,False,"ARCHIVED"),
    (True,False,False,"INVALID_EVIDENCE"),(True,True,True,"INCOMPATIBLE")])
def test_no_change_is_recorded(monkeypatch,enabled,matched,aged,reason):
    s = prepare(monkeypatch)
    if enabled:
        enable()
    eligible(s,monkeypatch,matched=matched,aged=aged)
    assert not snapshot()["current"]
    row, = snapshot()["items"]
    assert row["action"]=="RETAINED" and row["reason"]==reason
    assert row["from_rule"]==row["to_rule"]=="FX_GAP_V1"


def test_control_scope_and_opt_in(monkeypatch):
    s = prepare(monkeypatch)
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app,client=("127.0.0.1",1000),base_url="http://127.0.0.1:8000")
    path = "/api/markets/activation"
    assert client.get(path).json()["current"]==[]
    headers = {"origin":"http://127.0.0.1:4180"}
    req = dict(action="ENABLE",revision=act.ZERO)
    assert client.post(path,json=req,headers=headers).status_code==403
    app.state.paper_worker = SimpleNamespace(health="MONITORING")
    assert client.post(path,json=req,headers=headers).status_code==409
    app.state.activation_worker = act.Worker()
    assert client.post(path,json=req).status_code==403
    res = client.post(path,json=dict(req,report="secret"),headers=headers)
    assert res.status_code==422 and "secret" not in res.text
    assert client.post(path,json=req,headers=headers).json()["enabled"]
    assert client.post(path,json=req,headers=headers).status_code==409
    assert refresh(s)[0]["status"]=="RESERVED"
    first, = snapshot()["items"]
    assert first["action"]=="RETAINED" and first["reason"]=="NO_STAGED_CHANGE"
    change("PAUSE")
    change("REBIND",s)
    assert not snapshot()["enabled"]


def test_lost_pointer_blocks_only_new_entries(monkeypatch):
    s = prepare(monkeypatch)
    enable()
    with db.transaction() as conn:
        store.point(conn,act.STATE,"f"*64)
    assert refresh(s)[0]["reason"]=="FILTER_EVIDENCE_UNAVAILABLE"
    assert not ledger.audit(desk.FX)["pending"]


def test_drift_counts_only_active_closed_results():
    rows = [dict(identity="x",opened_ms=i,native_net=-1) for i in range(4)]
    assert act._deterioration(rows,"x",1)=="THREE_LOSSES"
    assert not act._deterioration(rows,"y",1)
    assert not act._deterioration(rows,"x",2)
    assert not act._deterioration(rows+[dict(rows[0],native_net=0,opened_ms=5)],"x",1)
    alternating = [dict(identity="x",opened_ms=i,native_net=1 if i%2 else -2) for i in range(10)]
    assert act._deterioration(alternating,"x",0)=="NEGATIVE_TEN_TRADES"
    assert not act._deterioration(alternating,"x",1)


def test_missing_report_at_boundary_cannot_activate(monkeypatch):
    s = prepare(monkeypatch)
    enable()
    key = eligible(s,monkeypatch)
    with db.transaction() as conn:
        doc = store.one(conn,review.KIND,key)
        store.point(conn,review.KIND+doc["protocol"],"0"*64)
    tomorrow(s,[110000,110020,110040])
    assert refresh(s)[0]["reason"]=="FILTER_EVIDENCE_UNAVAILABLE"
    assert not ledger.audit(desk.FX)["pending"]
    assert snapshot()["current"][0]["action"]=="STAGED"


def test_rebinding_invalidates_even_unused_consent_revision(monkeypatch):
    s = prepare(monkeypatch)
    proposed = act.Change(action="ENABLE",revision=snapshot()["revision"])
    change("PAUSE")
    change("REBIND",s)
    change("RESUME")
    with pytest.raises(HTTPException):
        act.change(proposed)
