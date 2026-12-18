"""Isolated learner histories with synthetic catalogues and receipt-linked events."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend import app as package
from research_backend.app import db, event_store, method_notes as notes
from research_backend.app.markets import providers, store, tape
from research_backend.app.markets.contracts import digest

METHOD = "capture.readiness.v1"
SECOND = "CRT:FX/H1-M5"
EVENT = "1"*64
ROOT = "/api/markets/methods/notes"
NOW = 1_790_000_000_000


def lesson(method=METHOD, title="Quote readiness"):
    data = dict(id=method, title=title, market="FX", source={"file": "sample"},
                example={"frames": [1, 2, 3], "note": "Example lesson, no advice"})
    return dict(data, revision=digest(data))


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path/"learning.sqlite3")
    with db.transaction() as conn:
        store.install(conn)
    monkeypatch.setattr(providers, "now", lambda: NOW)
    for key in ("client", "env", "read"):
        monkeypatch.setattr(providers, key, lambda *_: pytest.fail("Unexpected provider access"))
    catalog = {METHOD: lesson(), SECOND: lesson(SECOND)}
    pinned = {}

    def lookup(method_id, *, conn=None, event_key=None):
        if event_key:
            assert conn.in_transaction
            return deepcopy(pinned[event_key])
        return deepcopy(catalog[method_id])

    def pin(conn, method_id, stamp):
        assert conn.in_transaction and stamp == NOW
        return digest(catalog[method_id]) if method_id in catalog else None

    monkeypatch.setattr(package, "method_catalog", SimpleNamespace(lesson=lookup, pin=pin), raising=False)
    app = FastAPI()
    app.include_router(notes.router, prefix="/api/markets/methods")
    with TestClient(app) as api:
        yield SimpleNamespace(api=api, catalog=catalog, pinned=pinned)


def payload(method=METHOD, **changes):
    return dict(method_id=method, method_revision=lesson(method)["revision"],
                text="Check both sides.\nWait for the next observation.",
                tags=["missed confirmation", "risk"], next_review="2028-02-29") | changes


def emit(key, method=METHOD):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return event_store.emit(conn, key=key, stage="FEATURES_BLOCKED", severity="WARNING",
                                mode="RESEARCH", at_ms=NOW, reason="WARMUP", lesson=method)


def test_immutable_edits_retry_after_later_edit_and_catalog_removal(desk):
    initial = desk.api.post(ROOT, json=payload())
    assert initial.status_code == 200 and initial.headers["cache-control"] == "no-store"
    saved = initial.json()
    assert saved["lesson"] == lesson() and saved["event"] is saved["previous_id"] is None
    assert saved["version"] == 1 and saved["created_ms"] == NOW
    desk.catalog[METHOD] = lesson(title="A revised lesson")
    revised = notes.save(notes.Note(**payload(expected_id=saved["id"], text="Keep my original pin")))
    assert revised["lesson"] == saved["lesson"]
    assert revised["previous_id"] == saved["id"] and revised["version"] == 2
    new = payload(expected_id=revised["id"], method_revision=desk.catalog[METHOD]["revision"],
                  text="Study the new example", tags=[], next_review=None)
    current = desk.api.post(ROOT, json=new).json()
    assert current["lesson"] == desk.catalog[METHOD] and current["version"] == 3
    assert current["tags"] == [] and current["next_review"] is None
    desk.catalog.clear()
    assert desk.api.get(ROOT+"/"+saved["id"]).json() == saved
    assert desk.api.post(ROOT, json=payload()).json() == saved
    assert desk.api.post(ROOT, json=new).json() == current
    assert len(notes.history()["items"]) == 3
    assert not db.rows("SELECT * FROM market_ticket")
    for record in db.rows("SELECT id FROM desk_report"):
        with pytest.raises(HTTPException) as err:
            tape.saved(record["id"])
        assert err.value.status_code == 404


def test_event_requires_an_exact_existing_lesson_and_pins_the_original(desk):
    event = emit(EVENT)
    desk.pinned[EVENT] = desk.catalog[METHOD]
    desk.catalog[METHOD] = lesson(title="New version")
    emit("2"*64, method="other.method")
    emit("3"*64, method=None)
    for key, status in (("0"*64, 404), ("2"*64, 409), ("3"*64, 409)):
        assert desk.api.post(ROOT, json=payload(event_key=key)).status_code == status
    assert desk.api.post(ROOT, json=payload()).status_code == 409
    assert notes.history()["items"] == []
    saved = desk.api.post(ROOT, json=payload(event_key=EVENT)).json()
    assert saved["lesson"] == lesson() and saved["event"] == event
    assert "deliveries" not in saved["event"]
    desk.pinned.clear()
    assert notes.reopen(saved["id"]) == saved
    assert desk.api.post(ROOT, json=payload(event_key=EVENT)).json() == saved
    assert desk.api.post(ROOT, json=payload(expected_id=saved["id"])).status_code == 409
    assert event_store.page()["latest"] == 3


def test_same_clock_history_and_context_pagination_do_not_shift(desk):
    emit(EVENT)
    desk.pinned[EVENT] = desk.catalog[METHOD]
    general = notes.save(notes.Note(**payload()))
    linked = notes.save(notes.Note(**payload(event_key=EVENT)))
    other = notes.save(notes.Note(**payload(SECOND)))
    assert notes.history(SECOND)["items"][0]["id"] == other["id"]
    first = desk.api.get(ROOT, params={"limit": 2}).json()
    assert [r["id"] for r in first["items"]] == [other["id"], linked["id"]]
    assert first["next"] == linked["id"]
    assert all("lesson" not in r and "event" not in r for r in first["items"])
    changed = notes.save(notes.Note(**payload(expected_id=general["id"], text="Corrected")))
    second = desk.api.get(ROOT, params={"limit": 2, "before": first["next"]}).json()
    assert second["next"] is None and [r["id"] for r in second["items"]] == [general["id"]]
    for context, expected in ((EVENT, [linked]), ("GENERAL", [changed, general])):
        params = dict(method_id=METHOD, context=context)
        page = desk.api.get(ROOT, params=params).json()
        assert [r["id"] for r in page["items"]] == [r["id"] for r in expected]
        assert desk.api.get(ROOT, params=params | {"before": other["id"]}).status_code == 409
    page = notes.history(METHOD, limit=1)
    assert page["next"] == changed["id"]
    assert notes.history(METHOD, before=page["next"])["items"][0]["id"] == linked["id"]
    assert desk.api.get(ROOT, params={"context": EVENT}).status_code == 422
    assert desk.api.get(ROOT, params={"method_id": SECOND}).json()["items"][0]["id"] == other["id"]


def test_concurrent_commands_replay_once_and_conflicting_writers_do_not_fork(desk):
    def submit(fields):
        try:
            return notes.save(notes.Note(**fields))["id"]
        except HTTPException as error:
            assert error.status_code == 409
    with ThreadPoolExecutor(4) as pool:
        first, = set(pool.map(submit, [payload()]*4))
        attempts = list(pool.map(submit, [payload(expected_id=first, text=str(i)) for i in range(4)]))
    assert attempts.count(None) == 3
    assert [r["version"] for r in notes.history()["items"]] == [2, 1]
    assert notes.history()["items"][0]["previous_id"] == first


def test_invalid_inputs_and_unrelated_report_ids_do_not_echo_private_text(desk):
    secret = "private-example"
    for patch in ({"expected_id": secret}, {"tags": ["risk", "Risk"]}, {"tags": ["a,b"]},
                  {"tags": [""]}, {"text": " "}, {"text": "a\x00b"}, {"method_id": "invalid?"},
                  {"next_review": "2026-02-29"}, {"next_review": "20260228"},
                  {"text": secret*300}, {"lesson": {"title": secret}}):
        response = desk.api.post(ROOT, json=payload(**({"text": secret} | patch)))
        assert response.status_code == 422 and secret not in response.text
    response = desk.api.post(ROOT, json=payload(secret, text=secret))
    assert response.status_code == 404 and secret not in response.text
    response = desk.api.post(ROOT, content=b'{"text":"private-example\xff"}',
                             headers={"Content-Type": "application/json"})
    assert response.status_code in (400, 422) and secret not in response.text
    for params in ({"limit": 0}, {"limit": 101}, {"before": secret}, {"method_id": "bad?"},
                   {"method_id": METHOD, "context": secret}):
        response = desk.api.get(ROOT, params=params)
        assert response.status_code == 422 and secret not in response.text
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (EVENT, "OTHER", NOW, secret))
    assert desk.api.get(ROOT+"/"+EVENT).status_code == 404
    assert notes.history()["items"] == []


def test_roll_back_private_data_and_reject_corrupt_snapshot(desk, monkeypatch):
    original = notes._insert

    def interrupted(conn, kind, stamp, data):
        if kind.startswith(notes.PREFIX+"write/"):
            raise RuntimeError("Injected interruption")
        return original(conn, kind, stamp, data)

    with monkeypatch.context() as patch:
        patch.setattr(notes, "_insert", interrupted)
        with pytest.raises(RuntimeError):
            notes.save(notes.Note(**payload()))
    assert not db.rows("SELECT * FROM desk_report")
    saved = notes.save(notes.Note(**payload()))
    key = notes._snapshot_key(METHOD, saved["method_revision"])
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (EVENT, key, NOW, "private-example"))
    response = desk.api.get(ROOT+"/"+saved["id"])
    assert response.status_code == 409 and "private-example" not in response.text
