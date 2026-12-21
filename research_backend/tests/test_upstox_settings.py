"""Local Upstox credentials and offline quote checks."""
import os

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import kite_store, providers, routes, sources, store, upstox

BASE = "/research/api/markets/upstox/"
ORIGIN = "http://127.0.0.1:4180"
TOKEN = "fixture.opaque-token_123.test"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "research.db")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("TRADEFORGE_UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(providers, "_upstox", None)
    monkeypatch.setattr(providers, "_upstox_source", None)
    with db.transaction() as conn:
        store.install(conn)
    app = FastAPI()
    app.include_router(routes.router, prefix="/research")
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 9000), headers={"Origin": ORIGIN}) as client:
        yield client


def test_session_and_quote_check(desk, monkeypatch):
    calls = []

    def respond(req):
        calls.append(req.url.path)
        assert req.method == "GET" and req.url.host == "api.upstox.com"
        assert req.headers["authorization"] == "Bearer " + TOKEN
        assert req.url.params["instrument_key"] == "NSE_EQ|INE002A01018,BSE_EQ|INE002A01018"
        if len(calls) > 1:
            return httpx.Response(401, json={"message": TOKEN})
        quote = dict(symbol="RELIANCE", timestamp="2025-01-01T09:30:00+05:30", last_price=120)
        return httpx.Response(200, json=dict(status="success", data={
            "NSE_EQ:RELIANCE": dict(quote, instrument_token="NSE_EQ|INE002A01018"),
            "BSE_EQ:RELIANCE": dict(quote, instrument_token="BSE_EQ|INE002A01018", last_price=0),
        }))

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    assert desk.get(BASE + "status").status_code == 200
    response = desk.post(BASE + "credentials", json={"token": TOKEN})
    assert response.json()["source"] == "session" and TOKEN not in response.text
    assert sources.token() == TOKEN and not calls
    result = desk.post(BASE + "check", json={})
    assert result.json()["venues"] == {"NSE": "available", "BSE": "no_quote"}
    assert TOKEN not in result.text and calls == ["/v2/market-quote/quotes"]
    now = providers.now()
    monkeypatch.setattr(providers, "now", lambda: now + 300_001)
    assert not desk.get(BASE + "status").json()["venues"]
    failed = desk.post(BASE + "check", json={})
    assert failed.status_code == 403 and TOKEN not in failed.text
    providers.load_upstox()
    assert not providers.env("UPSTOX_ACCESS_TOKEN")


def test_connection_uses_confirmed_last_trade_for_small_clock_difference(desk, monkeypatch):
    assert desk.post(BASE + "credentials", json={"token": TOKEN}).status_code == 200
    now = 1797857401431
    monkeypatch.setattr(providers, "now", lambda: now)
    from datetime import UTC, datetime
    row = dict(symbol="RELIANCE", instrument_token=upstox.RELIANCE["NSE"], last_price=1235.50,
               timestamp=datetime.fromtimestamp((now+1472)/1000, UTC).isoformat(),
               last_trade_time=str(now-100000))

    async def fetch(*args):
        return {"NSE_EQ:RELIANCE": row, "BSE_EQ:RELIANCE": row}

    monkeypatch.setattr(sources, "fetch", fetch)
    monkeypatch.setattr(providers, "throttle", lambda *args: None)
    result = desk.post(BASE + "check", json={}).json()
    assert result["venues"] == {"NSE": "available", "BSE": "no_quote"}
    assert result["quotes"] == {"NSE": dict(price_paise=123550, traded_at=now-100000, ahead_ms=1472)}
    assert desk.get(BASE + "status").json() == result
    for trade in (None, "invalid", str(now+1), "0"):
        assert upstox.sample(dict(row, last_trade_time=trade), now) is None
    assert upstox.sample(row, now-5000) is None
    assert upstox.sample(dict(row, last_price=0), now) is None
    monkeypatch.setattr(providers, "now", lambda: now+300001)
    assert desk.get(BASE + "status").json()["quotes"] == {}


def test_guards_and_redaction(desk, monkeypatch):
    url = BASE + "credentials"
    for body in [{"token": TOKEN + "\nheader"}, {"token": TOKEN, "remember": "yes"},
                 {"token": TOKEN, "extra": 1}, {"token": TOKEN * 500}]:
        response = desk.post(url, json=body)
        assert response.status_code in (413, 422) and TOKEN not in response.text
    assert desk.post(url, json={"token": TOKEN}, headers={"Origin": "https://example.org"}).status_code == 403
    monkeypatch.setenv("TRADEFORGE_UPSTOX_ACCESS_TOKEN", TOKEN)
    assert desk.get(BASE + "status").json()["source"] == "environment"
    assert desk.post(url, json={"token": TOKEN}).status_code == 409
    assert desk.post(BASE + "forget", json={}).status_code == 409
    assert sources.token() == TOKEN
    desk.app.state.desk_preview = True
    assert desk.get(BASE + "status").status_code == 403
    assert desk.post(BASE + "check", json={}).status_code == 403


def test_windows_storage_and_removal(desk):
    response = desk.post(BASE + "credentials", json={"token": TOKEN, "remember": True})
    if os.name != "nt":
        assert response.status_code == 503
        assert not providers.env("UPSTOX_ACCESS_TOKEN")
        return
    assert response.json()["source"] == "windows"
    target = kite_store.path("Upstox")
    assert target != kite_store.path() and TOKEN.encode() not in target.read_bytes()
    providers.load_upstox()
    assert sources.token() == TOKEN
    target.write_bytes(b"broken")
    providers.load_upstox()
    assert desk.get(BASE + "status").json()["source"] == "unreadable"
    assert not providers.env("UPSTOX_ACCESS_TOKEN")
    assert desk.post(BASE + "forget", json={}).status_code == 200
    assert not target.exists()


def test_recording_blocks_changes_and_old_check_cannot_win(desk, monkeypatch):
    assert desk.post(BASE + "credentials", json={"token": TOKEN}).status_code == 200

    async def rotate(*args):
        providers._upstox = kite_store.UpstoxToken(token=TOKEN + "next")
        return {}

    monkeypatch.setattr(sources, "fetch", rotate)
    assert desk.post(BASE + "check", json={}).status_code == 409
    assert not desk.get(BASE + "status").json()["venues"]
    with db.transaction() as conn:
        conn.execute("""INSERT INTO market_capture(id,venue,provider,symbols,started,deadline,heartbeat,state)
                     VALUES('a','NSE','UPSTOX','[]',0,?,?, 'RUNNING')""", (2**51, providers.now()))
    assert desk.post(BASE + "forget", json={}).status_code == 409
    assert desk.post(BASE + "credentials", json={"token": TOKEN}).status_code == 409
    assert sources.token() == TOKEN + "next"
