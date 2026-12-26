"""Offline Kite browser handshake, token lifecycle and credential storage."""
import hashlib
import os
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import kite, kite_store, providers as p, routes, store
from research_backend.app.markets.contracts import IST

BASE = "/research/api/markets"
KITE = BASE + "/kite"
ORIGIN = "http://127.0.0.1:4180"
CREDS = dict(api_key="testAppKey", api_secret="testSecret", user_id="XX1234")


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "test.db")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for name in (*p._kite_fields, "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv("TRADEFORGE_" + name, raising=False)
    for name in ("_kite", "_kite_source", "_token", "_token_expiry"):
        monkeypatch.setattr(p, name, None)
    with db.transaction() as conn:
        store.install(conn)
    research_app = FastAPI()
    research_app.include_router(routes.router)
    app = FastAPI()
    app.mount("/research", research_app)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 9000), headers={"Origin": ORIGIN}) as client:
        client.research_app = research_app
        yield client


def post(desk, action, **body):
    return desk.post(KITE + "/" + action, json=body)


def begin(desk):
    response = post(desk, "login")
    assert "HttpOnly" in response.headers["set-cookie"]
    url = urlsplit(response.json()["url"])
    assert url.netloc == "kite.zerodha.com"
    params = parse_qs(url.query)
    assert params["api_key"] == [CREDS["api_key"]]
    nonce = parse_qs(params["redirect_params"][0])["tf_kite"][0]
    return dict(state=nonce, request_token="testRequest")


@pytest.fixture
def remote(monkeypatch):
    state = dict(exchanges=["NSE", "BSE"], user_id="XX1234", calls=[], error=None)
    def respond(req):
        state["calls"].append(req.url.path)
        assert req.url.host == "api.kite.trade"
        if req.url.path == "/session/token":
            values = parse_qs(req.content.decode())
            digest = hashlib.sha256(b"testAppKeytestRequesttestSecret").hexdigest()
            assert values["checksum"] == [digest]
            data = dict(user_id=state["user_id"], access_token="testAccess")
        else:
            assert req.headers["authorization"] == "token testAppKey:testAccess"
            if req.url.path == "/user/profile":
                data = dict(user_id=state["user_id"], exchanges=state["exchanges"])
            else:
                assert req.url.path == "/quote"
                if state["error"]:
                    return httpx.Response(403, json=dict(error_type=state["error"], message="testSecret"))
                data = state.get("quotes", {"NSE:RELIANCE": {"timestamp": "2026-01-01 09:30:00", "last_price": 120}})
        return httpx.Response(200, json=dict(status="success", data=data))
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    return state


def test_callback_is_private_one_time_and_browser_bound(desk, remote, monkeypatch):
    now = int(datetime(2026, 1, 1, 10, tzinfo=IST).timestamp() * 1000)
    monkeypatch.setattr(p, "now", lambda: now)
    saved = post(desk, "credentials", **CREDS)
    assert saved.json()["source"] == "session"
    attempt = begin(desk)
    cookie = desk.cookies.get(kite.COOKIE)
    desk.cookies.clear()
    assert post(desk, "session", **attempt).status_code == 403
    desk.cookies.set(kite.COOKIE, cookie)
    assert post(desk, "session", **dict(attempt, state="mismatch")).status_code == 403
    assert not remote["calls"]
    response = post(desk, "session", **attempt)
    assert response.status_code == 200, response.text
    assert response.json()["venues"] == {"NSE": "available", "BSE": "no_quote"}
    assert remote["calls"] == ["/session/token", "/user/profile", "/quote"]
    assert post(desk, "session", **attempt).status_code == 403
    for result in (saved, response, desk.get(BASE+"/preferences"), desk.get(KITE+"/status")):
        assert result.headers["cache-control"] == "no-store"
        for value in [*CREDS.values(), "testRequest", "testAccess"]:
            assert value not in result.text
    assert desk.get(BASE+"/capabilities").json()["BSE"]["configured"]
    now += kite.CHECK_TTL_MS
    assert desk.get(KITE+"/status").json()["venues"] == {}
    assert p.configured("NSE")
    now = int(datetime(2026, 1, 2, 6, tzinfo=IST).timestamp() * 1000)
    assert desk.get(KITE+"/status").json()["expired"]
    assert not p.configured("BSE")
    assert post(desk, "forget").json()["source"] is None
    assert not p.env("KITE_API_SECRET")


def test_broker_errors_and_disabled_exchange(desk, remote, monkeypatch):
    monkeypatch.setattr(p, "throttle", lambda *_: None)
    post(desk, "credentials", **CREDS)
    remote["user_id"] = "OTHER"
    assert post(desk, "session", **begin(desk)).status_code == 403
    assert not p.configured("NSE")
    remote.update(user_id="XX1234", exchanges=["BSE"], error="PermissionException")
    result = post(desk, "session", **begin(desk))
    assert result.json()["venues"] == dict(NSE="disabled", BSE="denied")
    assert p.configured("BSE") and "testSecret" not in result.text
    remote["error"] = "TokenException"
    assert post(desk, "check").status_code == 403
    assert not p.configured("NSE")
    assert not desk.get(KITE+"/status").json()["venues"]


def test_invalid_input_preview_and_identity_guards(desk, remote, monkeypatch):
    bad = post(desk, "credentials", **dict(CREDS, api_secret="bad secret!"))
    assert bad.status_code == 422 and "bad secret!" not in bad.text
    assert desk.post(KITE+"/credentials", json=CREDS, headers={"Origin":"https://example.org"}).status_code == 403
    assert post(desk, "credentials", **CREDS).status_code == 200
    attempt = begin(desk)
    monkeypatch.setattr(p, "now", lambda: 2**50)
    assert post(desk, "session", **attempt).status_code == 403
    fresh = begin(desk)
    post(desk, "disconnect")
    assert post(desk, "session", **fresh).status_code == 403
    with db.transaction() as conn:
        conn.execute("""INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state)
                     VALUES('a','NSE','KITE','[]',0,?,?, 'RUNNING')""", (2**51,p.now()))
    for action in ("disconnect", "forget", "login"):
        assert post(desk, action).status_code == 409
    assert post(desk, "credentials", **CREDS).status_code == 409
    desk.research_app.state.desk_preview = True
    for action in ("credentials", "login", "session", "check", "forget", "disconnect"):
        assert post(desk, action, **CREDS).status_code == 403
    assert desk.get(KITE+"/status").status_code == 403
    assert not remote["calls"]


def test_environment_and_memory_only(desk, monkeypatch):
    monkeypatch.setattr(kite_store, "path", lambda: None)
    assert post(desk, "credentials", remember=True, **CREDS).status_code == 503
    assert not p.env("KITE_API_KEY")
    assert post(desk, "credentials", **CREDS).json()["can_login"]
    p.load_kite()
    assert not p.env("KITE_API_KEY")
    monkeypatch.setenv("TRADEFORGE_KITE_API_KEY", "testAppKey")
    monkeypatch.setenv("TRADEFORGE_KITE_ACCESS_TOKEN", "externalToken")
    p.load_kite()
    assert p.configured("NSE")
    assert post(desk, "credentials", **CREDS).status_code == 409
    assert post(desk, "disconnect").json()["session"] is False
    assert not p.configured("NSE")


def test_platform_credential_storage(desk):
    result = post(desk, "credentials", remember=True, **CREDS)
    if os.name != "nt":
        assert result.status_code == 503
        assert not desk.get(KITE+"/status").json()["can_remember"]
        assert not p.env("KITE_API_SECRET")
        assert post(desk, "credentials", **CREDS).json()["source"] == "session"
        p.load_kite()
        assert not p.env("KITE_API_SECRET")
        return
    assert result.json()["source"] == "windows", result.text
    target = kite_store.path()
    assert all(value.encode() not in target.read_bytes() for value in CREDS.values())
    p._token = "testAccess"
    p.load_kite()
    assert p.env("KITE_API_SECRET") == CREDS["api_secret"] and not p.configured("NSE")
    target.write_bytes(b"invalid ciphertext")
    p.load_kite()
    assert p.kite_source() == "unreadable" and not p.env("KITE_API_SECRET")
    assert post(desk, "forget").status_code == 200
    assert not target.exists()


@pytest.mark.parametrize("quote", [
    {"timestamp": "2026-01-01 09:30:00"},
    {"last_price": 0, "timestamp": "2026-01-01 09:30:00"},
    {"last_price": 50, "timestamp": "not a date"},
    {"last_price": 51, "timestamp": "2098-01-01 10:00:00"},
])
def test_quote_probe_requires_a_valid_price_and_timestamp(desk, remote, quote):
    remote["quotes"] = {"NSE:RELIANCE": quote, "BSE:RELIANCE": {"timestamp": "2025-01-01 09:30:00", "last_price": 100}}
    post(desk, "credentials", **CREDS)
    result = post(desk, "session", **begin(desk))
    assert result.json()["venues"] == dict(NSE="no_quote", BSE="available")


def test_incomplete_check_does_not_look_like_a_completed_probe(desk, remote, monkeypatch):
    post(desk, "credentials", **CREDS)
    monkeypatch.setattr(p, "throttle", lambda *_: kite.check(False, "Busy", 429))
    result = post(desk, "session", **begin(desk)).json()
    assert result["probe_failed"] and result["session"]
    assert result["checked_at"] is None and result["venues"] == {}


def test_connection_tag_changes_on_reauthentication_even_for_same_account(desk, remote, monkeypatch):
    monkeypatch.setattr(p, "throttle", lambda *_: None)
    post(desk, "credentials", **CREDS)
    first = post(desk, "session", **begin(desk)).json()["connection"]
    assert first and first == desk.get(KITE+"/status").json()["connection"]
    second = post(desk, "session", **begin(desk)).json()["connection"]
    assert second and second != first
    assert post(desk, "disconnect").json()["connection"] is None


def test_cookie_path_follows_root_path_and_content_type_normalization(desk, remote, monkeypatch, tmp_path):
    monkeypatch.setattr(p, "throttle", lambda *_: None)
    # Mounted under /research: cookie set and delete paths use /research/api/markets/kite and SameSite=lax
    assert post(desk, "credentials", **CREDS).status_code == 200
    login = post(desk, "login")
    set_cookie = login.headers["set-cookie"]
    assert "Path=/research/api/markets/kite" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    url = urlsplit(login.json()["url"])
    nonce = parse_qs(parse_qs(url.query)["redirect_params"][0])["tf_kite"][0]
    session = post(desk, "session", state=nonce, request_token="testRequest")
    assert session.status_code == 200
    del_cookie = session.headers["set-cookie"]
    assert "Path=/research/api/markets/kite" in del_cookie
    assert "samesite=lax" in del_cookie.lower()

    # Content-Type media type normalized with strip().lower()
    normalized = desk.post(
        KITE + "/credentials",
        json=CREDS,
        headers={"Origin": ORIGIN, "Content-Type": "  Application/JSON ; charset=utf-8"},
    )
    assert normalized.status_code == 200

    # Duplicate Origin headers rejected on /api/markets/* POST
    dup = desk.post(
        KITE + "/credentials",
        json=CREDS,
        headers=httpx.Headers([("Origin", ORIGIN), ("Origin", ORIGIN), ("Content-Type", "application/json")]),
    )
    assert dup.status_code == 403

    # Duplicate Content-Type headers rejected on /api/markets/* POST
    dup_ct = desk.post(
        KITE + "/credentials",
        json=CREDS,
        headers=httpx.Headers([
            ("Origin", ORIGIN),
            ("Content-Type", "application/json"),
            ("Content-Type", "application/json"),
        ]),
    )
    assert dup_ct.status_code == 403

    # root_path=None falls back cleanly
    assert kite.cookie_path(type("Req", (), {"scope": {"root_path": None}})()) == "/api/markets/kite"

    # Standalone (root_path == ""): cookie path uses /api/markets/kite and SameSite=lax on delete
    standalone = FastAPI()
    standalone.include_router(routes.router)
    with TestClient(standalone, base_url=ORIGIN, client=("127.0.0.1", 9000), headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/markets/kite/credentials", json=CREDS).status_code == 200
        s_login = client.post("/api/markets/kite/login", json={})
        assert s_login.status_code == 200, s_login.text
        assert "Path=/api/markets/kite" in s_login.headers["set-cookie"]
        assert "samesite=lax" in s_login.headers["set-cookie"].lower()
        s_url = urlsplit(s_login.json()["url"])
        s_nonce = parse_qs(parse_qs(s_url.query)["redirect_params"][0])["tf_kite"][0]
        s_session = client.post("/api/markets/kite/session", json=dict(state=s_nonce, request_token="testRequest"))
        assert s_session.status_code == 200, s_session.text
        assert "Path=/api/markets/kite" in s_session.headers["set-cookie"]
        assert "samesite=lax" in s_session.headers["set-cookie"].lower()


def test_kite_store_vault_rejects_oversized_and_hardlinked_files(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "vault.db")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    target = tmp_path / "TradeForge" / "Kite" / "vault.bin"
    target.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(kite_store, "path", lambda provider="Kite": target)

    # Oversized vault rejected
    target.write_bytes(b"x" * (kite_store.MAX_BYTES + 1))
    with pytest.raises(OSError, match="Unsafe credential storage"):
        kite_store.load()

    # Hardlinked vault rejected
    other = tmp_path / "alias.bin"
    other.write_bytes(b"ciphertext")
    target.unlink()
    target.hardlink_to(other)
    with pytest.raises(OSError, match="Unsafe credential storage"):
        kite_store.load()

    # Reparse attribute rejected on forget()
    target.unlink()
    target.write_bytes(b"ciphertext")
    monkeypatch.setattr(kite_store, "_is_reparse", lambda info: True)
    with pytest.raises(OSError, match="Linked credential storage"):
        kite_store.forget()
