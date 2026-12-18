"""Offline mobile settings and dispatch against disposable storage and a fake TLS boundary."""
import asyncio
from hashlib import sha256
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, event_credentials as credentials, event_mobile as mobile, event_store
from research_backend.app.markets import kite_store, providers, routes, store

ROOT = "/api/markets/events/mobile"
TOKEN = "12345:" + "synthetic_" * 4
CHAT = "796278125"
ORIGIN = "http://127.0.0.1:4180"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(db, "DATABASE", tmp_path / "research.sqlite3")
    with db.transaction() as conn:
        store.install(conn)
    ctx = SimpleNamespace(now=1_750_000_000_000, protected={}, target=tmp_path/"telegram"/"test.bin",
                          stop=asyncio.Event())
    monkeypatch.setattr(providers, "now", lambda: ctx.now)
    monkeypatch.setattr(credentials, "path", lambda: ctx.target)

    def protect(data, scope, *, decrypt=False):
        if decrypt:
            if (scope, data) not in ctx.protected:
                raise OSError("Unknown fixture key")
            return ctx.protected[scope, data]
        opaque = sha256(scope + data).digest()
        ctx.protected[scope, opaque] = data
        return opaque

    monkeypatch.setattr(kite_store, "protect", protect)
    response = Mock(status=200)
    response.read.return_value = acknowledgement()
    connection = Mock()
    connection.getresponse.return_value = response
    ctx.http = Mock(return_value=connection)
    ctx.connection, ctx.response = connection, response
    monkeypatch.setattr(mobile.http.client, "HTTPSConnection", ctx.http)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 1000), headers={"Origin": ORIGIN}) as api:
        ctx.api = api
        yield ctx
    credentials._pin.cache_clear()
    for table in ("desk_policy", "desk_report"):
        payloads = json.dumps(db.rows("SELECT payload FROM " + table))
        assert TOKEN not in payloads and CHAT not in payloads


def acknowledgement(chat=CHAT):
    return json.dumps(dict(ok=True, result=dict(message_id=42, chat=dict(id=int(chat), type="private")))).encode()


def save(desk, chat=CHAT):
    revision = desk.api.get(ROOT).json()["revision"]
    response = desk.api.post(ROOT+"/save", json=dict(
        revision=revision, bot_token=TOKEN, chat_id=chat, consent=True))
    assert response.status_code == 200 and response.json()["state"] == "READY"
    assert TOKEN not in response.text and chat not in response.text
    return response.json()


def preferences(enabled):
    return event_store.save_preferences(event_store.Preferences(**dict(event_store.get_preferences(), mobile=enabled)))


def emit(desk, identifier, stage="FILL"):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return event_store.emit(conn, key=sha256(identifier.encode()).hexdigest(), stage=stage, severity="CRITICAL",
                                mode="PAPER", at_ms=desk.now, venue="FX", symbol="EURUSD",
                                reason="CONFIDENTIAL", lesson="private.fields")


def delivery(index=-1):
    event = event_store.page()["items"][index]
    return next(row for row in event["deliveries"] if row["channel"] == "MOBILE")


def test_settings_save_reload_and_forget_never_send_a_message(desk):
    first = desk.api.get(ROOT)
    assert first.headers["cache-control"] == "no-store"
    assert first.json() == dict(state="DISABLED", supported=True, enabled=False, channel="TELEGRAM",
                                revision=credentials.EMPTY)
    assert not desk.target.exists()
    saved = save(desk)
    assert saved["enabled"] and saved["revision"] != credentials.EMPTY
    assert TOKEN.encode() not in desk.target.read_bytes() and CHAT.encode() not in desk.target.read_bytes()
    original = credentials.binding()
    credentials._pin.cache_clear()
    assert credentials.binding() == original and original not in json.dumps(saved)
    assert credentials.load().chat_id == CHAT and TOKEN not in repr(credentials.load())
    assert desk.api.post(ROOT+"/forget", json={"revision": credentials.EMPTY}).status_code == 409
    assert credentials.binding() == original
    result = desk.api.post(ROOT+"/forget", json={"revision": saved["revision"]})
    assert result.json()["state"] == "DISABLED" and credentials.binding() is None
    assert desk.api.post(ROOT+"/save", json=dict(revision=credentials.EMPTY, bot_token=TOKEN,
                                               chat_id=CHAT, consent=True)).status_code == 409
    desk.http.assert_not_called()


@pytest.mark.parametrize("change", [
    dict(bot_token="https://example.org/path/SECRET"), dict(chat_id="@SECRET"),
    dict(chat_id="-12345"), dict(chat_id=str(2**52)), dict(consent=False),
    dict(consent=1), dict(extra="SECRET"), dict(bot_token=" "+TOKEN), dict(chat_id=1234),
])
def test_bad_settings_cannot_echo_secrets_or_write(desk, change):
    request = dict(bot_token=TOKEN, chat_id=CHAT, consent=True, revision=credentials.EMPTY) | change
    response = desk.api.post(ROOT+"/save", json=request)
    assert response.status_code == 422
    assert all(s not in response.text for s in (TOKEN, CHAT, "SECRET"))
    assert not desk.target.exists()
    desk.http.assert_not_called()


def test_local_scope_unsupported_and_locked_profiles(desk, monkeypatch):
    body = dict(bot_token=TOKEN, chat_id=CHAT, consent=True, revision=credentials.EMPTY)
    assert desk.api.post(ROOT+"/save", json=body, headers={"Origin":"https://other.example"}).status_code == 403
    assert desk.api.post(ROOT+"/save", json={"secret":"x"*3000}).status_code == 413
    duplicate = b'{"revision":"earlier",' + json.dumps(body).encode()[1:]
    assert desk.api.post(ROOT+"/save", content=duplicate, headers={"Content-Type":"application/json"}).status_code == 422
    with monkeypatch.context() as guard:
        guard.setattr(credentials, "path", lambda: None)
        assert desk.api.get(ROOT).json()["state"] == "UNSUPPORTED"
        assert desk.api.post(ROOT+"/save", json=body).status_code == 503
    with monkeypatch.context() as guard:
        guard.setattr(mobile.supervisor_lock, "managed", lambda: True)
        assert desk.api.get(ROOT).status_code == 403
        assert desk.api.post(ROOT+"/save", json=body).status_code == 403
    save(desk)
    original = desk.target
    desk.target = original.with_name("another.bin")
    desk.target.write_bytes(original.read_bytes())
    assert desk.api.get(ROOT).json()["state"] == "LOCKED"
    assert credentials.binding() is None
    desk.target.unlink()
    desk.target.hardlink_to(original)
    assert desk.api.get(ROOT).json()["state"] == "LOCKED"
    assert desk.api.post(ROOT+"/save", json=body).status_code == 503
    assert not credentials.binding()
    desk.http.assert_not_called()


def test_settings_and_subscription_are_separate_and_only_future_alerts_deliver(desk, caplog):
    emit(desk, "before")
    save(desk)
    emit(desk, "unsubscribed")
    assert mobile.dispatch(desk.stop) is None
    desk.http.assert_not_called()
    preferences(True)
    event = emit(desk, "after")
    assert mobile.dispatch(desk.stop)["state"] == "DELIVERED"
    assert [delivery(i)["state"] for i in range(3)] == ["DISABLED", "DISABLED", "DELIVERED"]
    desk.http.assert_called_once_with("api.telegram.org", timeout=5)
    desk.connection.set_debuglevel.assert_called_once_with(0)
    request = desk.connection.request.call_args
    assert request.args == ("POST", "/bot"+TOKEN+"/sendMessage")
    payload = json.loads(request.kwargs["body"])
    assert payload["chat_id"] == int(CHAT) and payload["protect_content"] is True
    assert "PAPER" in payload["text"] and "Fill" in payload["text"]
    assert all(s not in payload["text"] for s in (event["key"], CHAT, TOKEN, "EURUSD", "CONFIDENTIAL", "private.fields"))
    assert all(s not in caplog.text for s in (TOKEN, CHAT))
    desk.now += 2000
    assert mobile.dispatch(desk.stop) is None
    desk.connection.request.assert_called_once()


def test_replacing_or_forgetting_recipient_permanently_revokes_old_delivery(desk):
    save(desk)
    previous = preferences(True)
    emit(desk, "old")
    first = credentials.binding()
    save(desk)
    assert credentials.binding() != first
    assert not event_store.get_preferences()["mobile"] and delivery()["state"] == "SUPERSEDED"
    with pytest.raises(mobile.HTTPException):
        event_store.save_preferences(event_store.Preferences(**previous))
    preferences(True)
    mobile.dispatch(desk.stop)
    desk.http.assert_not_called()
    emit(desk, "pending")
    assert desk.api.post(ROOT+"/forget", json={"revision": desk.api.get(ROOT).json()["revision"]}).is_success
    assert delivery()["state"] == "SUPERSEDED"
    save(desk, "991001")
    preferences(True)
    mobile.dispatch(desk.stop)
    desk.http.assert_not_called()


def test_check_current_consent_after_connect_and_before_send(desk):
    saved = save(desk)
    preferences(True)
    emit(desk, "revoke")

    results = []
    def revoke():
        results.append(desk.api.post(ROOT+"/forget", json={"revision": saved["revision"]}).status_code)
        try:
            preferences(False)
        except mobile.HTTPException as exc:
            results.append(exc.status_code)
        desk.stop.set()

    desk.connection.connect.side_effect = revoke
    assert mobile.dispatch(desk.stop)["state"] == "SUPERSEDED"
    assert results == [409,409]
    desk.connection.request.assert_not_called()
    desk.connection.close.assert_called_once()
    assert preferences(False)["mobile"] is False


@pytest.mark.parametrize("before_send", [True, False])
def test_hard_deadline_cancels_late_connect_and_never_retries_unknown_delivery(desk, monkeypatch, before_send):
    save(desk)
    preferences(True)
    emit(desk, "timeout")
    monkeypatch.setattr(mobile, "WALL_SECONDS", .2)
    release, closed = threading.Event(), threading.Event()
    desk.connection.close.side_effect = closed.set
    blocked = desk.connection.connect if before_send else desk.response.read
    blocked.side_effect = lambda *args: release.wait(2)
    try:
        state = mobile.dispatch(desk.stop)
        assert not closed.is_set()
        assert state["reason"] == ("MOBILE_UNAVAILABLE" if before_send else "MOBILE_UNCERTAIN")
        assert state["state"] == ("RETRY" if before_send else "FAILED")
        assert preferences(False)["mobile"] is False
    finally:
        release.set()
        assert closed.wait(2)
    assert desk.connection.request.call_count == int(not before_send)


@pytest.mark.parametrize("scenario", ["timeout", "malformed", "wrong_chat", "redirect", "oversize"])
def test_lost_or_untrusted_acknowledgement_is_terminal(desk, scenario, caplog):
    save(desk)
    preferences(True)
    emit(desk, "failure", stage="PRIVATE_STAGE")
    if scenario == "timeout":
        desk.connection.getresponse.side_effect = TimeoutError("https://private/"+TOKEN)
    elif scenario == "malformed":
        desk.response.read.return_value = b'{"ok":true}'
    elif scenario == "wrong_chat":
        desk.response.read.return_value = acknowledgement("76543")
    elif scenario == "redirect":
        desk.response.status = 307
    else:
        desk.response.read.return_value = b"x"*16385
    result = mobile.dispatch(desk.stop)
    assert result["state"] == "FAILED" and result["reason"] == "MOBILE_UNCERTAIN"
    assert "PRIVATE_STAGE" not in json.loads(desk.connection.request.call_args.kwargs["body"])["text"]
    desk.now += 100_000
    assert mobile.dispatch(desk.stop) is None
    desk.connection.request.assert_called_once()
    assert TOKEN not in caplog.text and TOKEN not in json.dumps(delivery())


def test_rate_limit_and_connection_errors_obey_outbox_retry(desk):
    save(desk)
    preferences(True)
    emit(desk, "rate")
    desk.response.status = 429
    desk.response.read.return_value = b'{"ok":false,"parameters":{"retry_after":90}}'
    assert mobile.dispatch(desk.stop)["reason"] == "RATE_LIMITED"
    desk.now += 89_999
    assert mobile.dispatch(desk.stop) is None
    desk.now += 1
    desk.connection.connect.side_effect = OSError("private")
    assert mobile.dispatch(desk.stop)["reason"] == "MOBILE_UNAVAILABLE"
    assert desk.connection.request.call_count == 1
    desk.now += 30_000
    desk.connection.connect.side_effect = None
    desk.response.status = 403
    assert mobile.dispatch(desk.stop)["reason"] == "MOBILE_REJECTED"
    assert delivery()["state"] == "FAILED" and delivery()["attempts"] == 3


def test_worker_isolates_outbox_failures_and_stops(desk, monkeypatch):
    def unavailable(stop):
        raise OSError("private")

    async def run():
        calls = Mock(side_effect=unavailable)
        monkeypatch.setattr(mobile, "dispatch", calls)
        monkeypatch.setattr(mobile, "POLL_SECONDS", .005)
        task = asyncio.create_task(mobile.supervise(desk.stop))
        for _ in range(100):
            if calls.call_count >= 2:
                break
            await asyncio.sleep(.005)
        desk.stop.set()
        await asyncio.wait_for(task, .5)
        assert calls.call_count >= 2

    asyncio.run(run())
    desk.http.assert_not_called()
