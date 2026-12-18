"""Public references and event-specific versions in a throwaway learning store."""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, event_store, method_catalog as library
from research_backend.app.markets import routes, store, tape

ROOT = "/api/markets/methods"


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"methods.db")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    app=FastAPI()
    app.include_router(routes.router)
    origin="http://127.0.0.1:4180"
    with TestClient(app,base_url=origin,headers={"Origin":origin},client=("127.0.0.1",1234)) as http:
        yield http


@pytest.mark.parametrize("q,market,key",[
    ("FVG","FX","indicator.fair_value_gap"),("SMT","FX","strategy.smt"),
    ("vwap","India","cash.signal.vwap"),("capital limit","FX","paper.reservations.v1"),
    ("NO_BOOK","India","outcome.markets.forward.no_book"),
    ("PEER_MISSING","India","capture.readiness.v1"),
    ("H4/M15","FX","crt.study.frames.h4/m15"),
])
def test_search_returns_versioned_material(client,q,market,key):
    page=client.get(ROOT,params=dict(q=q,market=market)).json()
    match=next(item for item in page["items"] if item["id"]==key)
    result=client.get(ROOT+"/lesson",params={"id":key}).json()
    assert match["revision"]==result["revision"] and len(result["revision"])==64
    assert len(result["source_digest"])==64
    assert page["coverage"]["references"] + page["coverage"]["lessons"] == page["coverage"]["indexed"]


def test_no_profile_inputs_or_implicit_lesson_claims(client):
    assert client.get(ROOT,params={"q":"..."}).json()["total"]==0
    assert client.get(ROOT,params={"q":"हिन्दी"}).json()["total"]==0
    assert client.get(ROOT+"/lesson",params={"id":"saved.not-a-public-method"}).status_code==404
    rows=library._searchable()
    assert len(rows)>2000 and len(rows)==len({item["id"] for item,_,_ in rows})
    assert not any(item["id"].startswith("saved.") for item,_,_ in rows)
    for key in library.LESSONS:
        lesson=library.lesson(key)
        assert lesson["source_digest"] and lesson["status"]=="LESSON"
        assert all(library.lesson(p) for p in lesson["prerequisites"])


def test_event_keeps_exact_version_and_note_after_catalog_update(client,monkeypatch):
    key="1"*64
    name="paper.reservations.v1"
    original=library.lesson(name)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        event_store.emit(conn,key=key,stage="REJECTED",severity="WARNING",mode="PAPER",
                         at_ms=100,reason="CAPITAL_LIMIT",lesson=name)
    monkeypatch.setattr(library,"_current",lambda method:dict(original,title="Replacement",revision="2"*64))
    assert client.get(ROOT+"/lesson",params={"id":name,"event_key":key}).json()==original
    assert client.get(ROOT+"/lesson",params={"id":"trade.rr","event_key":key}).status_code==409
    assert client.get(ROOT+"/lesson",params={"id":name}).json()["title"]=="Replacement"
    body=dict(method_id=name,method_revision=original["revision"],text="Check shared capital.",event_key=key)
    response=client.post(ROOT+"/notes",json=body).json()
    assert response["lesson"]==original and response["event"]["reason"]=="CAPITAL_LIMIT"
    assert client.get(ROOT+"/notes/"+response["id"]).json()==response
    with pytest.raises(HTTPException):
        tape.saved(response["id"])
    assert client.post(ROOT+"/notes",json=body,headers={"Origin":"https://example.org"}).status_code==403
    assert len(event_store.page()["items"])==1


def test_old_event_without_a_stored_lesson_is_labelled_as_a_current_reference(client,monkeypatch):
    monkeypatch.setattr(library,"pin",lambda *args:None)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        event_store.emit(conn,key="6"*64,stage="CLOSED",severity="INFO",mode="PAPER",
                         at_ms=100,lesson="paper.reservations.v1")
    reference=library.lesson("paper.reservations.v1",event_key="6"*64)
    assert reference["legacy_reference"] is True
    assert reference["revision"]!=library.lesson("paper.reservations.v1")["revision"]


def test_missing_index_does_not_prevent_protective_event(client,monkeypatch,tmp_path):
    library._current.cache_clear()
    library._sources.cache_clear()
    try:
        monkeypatch.setattr(library,"INDEX",Path(tmp_path/"missing.jsonl"))
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            event_store.emit(conn,key="5"*64,stage="CLOSED",severity="INFO",mode="PAPER",
                             at_ms=100,lesson="paper.reservations.v1")
        assert library.lesson("paper.reservations.v1",event_key="5"*64)["source_digest"] is None
        assert event_store.page()["items"][0]["stage"]=="CLOSED"
    finally:
        library._current.cache_clear()
        library._sources.cache_clear()
