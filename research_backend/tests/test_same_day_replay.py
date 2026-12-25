"""Public replay boundaries over controlled, disposable saved candle receipts."""
import base64
import json
import os
import subprocess
import sys

import pytest

from research_backend.app import db, main, saved_history, storage
from research_backend.tests.test_mt5_time_domains import clock, stamp
from test_mt5_recorded_cutoff import CLOSE, png_bytes, receipt, iso

URL = "/api/replay/sessions"
FEED = "mt5-34f7bdfcb4b6"


def partition(close, offset, provider="MT5", malformed=False):
    first = close + offset - 600
    bars = [dict(bar, time=first + 60*i, available_at=first + 60*(i+1))
            for i, bar in enumerate(receipt()["capture"]["primary"]["bars"])]
    bars[-1]["available_at"] = first + (555 if malformed else 660)
    storage.write_partition(provider, FEED if provider == "MT5" else "utc-control",
                            "EURUSD", "candles", "M1", "BID", bars)
    return bars


def capture(client, bars, source, ranged):
    payload = dict(symbol="EURUSD", timeframe="M1", source=source)
    if ranged:
        payload.update(start=bars[0]["time"], end=bars[-1]["time"]+120, window_bars=5000)
    response = client.post(URL, json=payload)
    print("CAPTURE", json.dumps(dict(request=payload, status=response.status_code,
          result=[b["time"] for b in response.json()["market"]["candles"]]
          if response.is_success else response.json())))
    return response


def test_reject_before_close(client, monkeypatch):
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(CLOSE+86400))
    bars = partition(CLOSE, 7200, malformed=True)
    before = db.rows("select id from replay_sessions")
    responses = [capture(client, bars, "MT5_SAVED", ranged) for ranged in (True, False)]
    assert [r.status_code for r in responses] == [409, 409]
    assert db.rows("select id from replay_sessions") == before


@pytest.mark.parametrize("close,offset,provider", [(CLOSE,7200,"MT5"), (stamp("2026-06-11T10:30"),10800,"MT5"), (CLOSE,0,"DUKASCOPY")])
@pytest.mark.parametrize("elapsed,count", [(59,9),(60,10),(7260,10)])
def test_capture_at_receipt(client, monkeypatch, close, offset, provider, elapsed, count):
    bars = partition(close, offset, provider)
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(close+elapsed))
    responses = [capture(client, bars, provider+"_SAVED", ranged) for ranged in (False,True)]
    for response in responses:
        assert response.status_code == 201, response.text
        assert [b["time"] for b in response.json()["market"]["candles"]] == [b["time"] for b in bars[:count]]


@pytest.mark.parametrize("count", [9,10])
def test_quick_chart_review(client, plan, monkeypatch, count):
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(CLOSE+86400))
    bars = partition(CLOSE, 7200)
    session = capture(client, bars, "MT5_SAVED", False).json()
    native = bars[count-1]["available_at"]
    utc = native-7200
    snap = client.post("/api/chart-snapshots", json=dict(symbol="EURUSD", timeframe="M1", source="MT5_SAVED",
        cutoff=utc, chart_cutoff_native=native, clock_replay_session_id=session["id"],
        png=base64.b64encode(png_bytes()).decode()))
    assert snap.status_code == 201, snap.text
    tid = client.post("/api/trades", json=plan|dict(snapshot_id=snap.json()["id"],timeframe="M1",
                                                    knowledge_cutoff_utc=iso(utc))).json()["id"]
    assert client.post("/api/trades/"+tid+"/decline", json=dict(reason="Review quick chart")).is_success
    url = "/api/learning/reviews/"+tid+"/1"
    blind = client.get(url).json()
    print("QUICK_REVIEW", json.dumps(dict(session=session["id"],snapshot=snap.json(),trade=tid,review=blind)))
    assert len(blind["prompt"]["lanes"]) == 1
    lane = blind["prompt"]["lanes"][0]
    for actual, original in zip(lane["bars"], bars[:count], strict=True):
        assert actual["available_at"] == original["available_at"]-7200
        assert all(actual[k] == original[k] for k in ("time","open","high","low","close"))
    # Start a fresh interpreter and API lifespan over the original files.
    script = """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from research_backend.app import db, storage
from research_backend.app.main import app
db.DATABASE = Path(sys.argv[1])
storage.MARKET_DIR = Path(sys.argv[2])
with TestClient(app, base_url="http://127.0.0.1") as api:
    response = api.get(sys.argv[3])
    response.raise_for_status()
    print(response.json()["prompt_hash"])
"""
    with client.offline():
        reopened_hash = subprocess.check_output(
            [sys.executable, "-c", script, str(db.DATABASE), str(storage.MARKET_DIR), url],
            env={**os.environ, "TRADEFORGE_DATA_DIR":str(db.DATABASE.parent)}, text=True
        ).strip().splitlines()[-1]
    assert reopened_hash == blind["prompt_hash"]
    print("RESTART", json.dumps(dict(trade=tid, count=count, prompt_hash=reopened_hash)))
    assessed = client.post(url+"/assess",json=dict(prompt_hash=blind["prompt_hash"],assessment="Reviewed visible primary candles"))
    assert assessed.is_success and assessed.json()["prompt"] == blind["prompt"]


def test_preexisting_bad_quick_session_cannot_freeze(client, monkeypatch):
    from hashlib import sha256
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(CLOSE+86400))
    bars = partition(CLOSE, 7200)
    session = capture(client, bars, "MT5_SAVED", False).json()
    raw = json.loads(db.one("SELECT payload FROM replay_sessions WHERE id=?", (session["id"],))["payload"])
    raw["market"]["candles"][-1]["available_at"] = bars[-1]["time"] + 15
    payload = json.dumps(raw, sort_keys=True, separators=(",", ":"))
    legacy_id = sha256(payload.encode()).hexdigest()
    with db.transaction() as conn:
        conn.execute("INSERT INTO replay_sessions VALUES(?,?,?,?,?,?)",
                     (legacy_id, "EURUSD", "M1", "MT5_SAVED", payload, iso(CLOSE+86400)))
    assert client.get(URL+"/"+legacy_id).status_code == 409
    r = client.post("/api/chart-snapshots", json=dict(symbol="EURUSD", timeframe="M1", source="MT5_SAVED",
        cutoff=CLOSE-45, chart_cutoff_native=CLOSE+7200-45, clock_replay_session_id=legacy_id,
        png=base64.b64encode(png_bytes()).decode()))
    assert r.status_code == 409
    assert db.rows("SELECT id FROM chart_snapshots") == []
    assert db.one("SELECT payload FROM replay_sessions WHERE id=?", (legacy_id,))["payload"] == payload
