"""The plotted OHLC digest must survive different numeric encodings and pin orders."""
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile
from datetime import datetime

import pytest

from test_candle_overlap_integrity import PROVIDERS, reads
from test_saved_selection import DUKA, candles, freeze, legacy_partition
from test_same_day_replay import CLOSE, URL, db, iso, png_bytes, storage


def restarted_hash(url):
    script = """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from research_backend.app import db
from research_backend.app.main import app
db.DATABASE = Path(sys.argv[2])
with TestClient(app, base_url="http://127.0.0.1") as api:
    response = api.get(sys.argv[1])
    response.raise_for_status()
    print(response.json()["prompt_hash"])
"""
    env = {**os.environ, "TRADEFORGE_DATA_DIR": str(db.DATABASE.parent)}
    return subprocess.check_output([sys.executable, "-c", script, url, str(db.DATABASE)], env=env, text=True).strip().splitlines()[-1]


def lane(feed, pins, rows):
    return dict(role="primary", symbol="EURUSD", timeframe="M1", feed_id=feed, price_basis="BID",
                partitions=[{k:p[k] for k in ("id", "sha256")} for p in pins],
                bars=[{k:b[k] for k in ("time", "open", "high", "low", "close")} for b in rows])


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("mode", ["float", "integer", "overlap", "reverse_encoding"])
@pytest.mark.parametrize("quick", [True, False])
def test_numeric_price_round_trip(client, monkeypatch, plan, provider, feed, offset, mode, quick):
    freeze(monkeypatch, CLOSE + 60)
    rows = candles(offset)
    integers = [{k:int(v) for k,v in row.items()} for row in rows]
    batches = [integers if mode in ("integer", "reverse_encoding") else rows]
    if mode in ("overlap", "reverse_encoding"):
        batches.append((integers if mode == "overlap" else rows)[-1:])
    pins = [storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", batch)
            for batch in batches]
    context = dict(symbol="EURUSD", timeframe="M1", source=provider+"_SAVED")
    request = context | dict(start=CLOSE-600, end=CLOSE, range_domain="UTC")
    if not quick:
        request["window_bars"] = 5000
    result = client.post(URL, json=request)
    assert result.status_code == 201, result.text
    session = result.json()
    market = session["market"]
    assert {p["id"] for p in pins} == {p["id"] for p in market["partitions"]}
    assert len(market["candles"]) == 10
    payload = context | dict(cutoff=CLOSE, png=base64.b64encode(png_bytes()).decode())
    if offset:
        payload.update(chart_cutoff_native=CLOSE+offset, clock_replay_session_id=session["id"])
    if quick:
        payload["lanes"] = [lane(feed, market["partitions"], market["candles"])]
    else:
        payload.update(replay_lanes=["primary"], decision_replay=dict(
            session_id=session["id"], view="primary", position=9, time=rows[-1]["time"]))
    saved = client.post("/api/chart-snapshots", json=payload)
    assert saved.status_code == 201, saved.text
    snap = saved.json()
    plotted = lane(feed, pins, rows)["bars"]
    golden = hashlib.sha256(json.dumps(plotted, sort_keys=True, separators=(",",":")).encode()).hexdigest()
    assert snap["lanes"][0]["ohlc_sha256"] == golden
    assert snap["lanes"][0]["partitions"] == market["partitions"]
    trade = client.post("/api/trades", json=plan | dict(
        timeframe="M1", snapshot_id=snap["id"], knowledge_cutoff_utc=iso(CLOSE)))
    assert trade.status_code == 201, trade.text
    tid = trade.json()["id"]
    exported = client.post("/api/ai/exports/"+tid)
    assert exported.status_code == 201, exported.text
    download = client.get(exported.json()["download_url"].removeprefix("/research"))
    assert download.status_code == 200
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert archive.testzip() is None
        manifest = json.loads(archive.read("manifest.json"))
        assert datetime.fromisoformat(manifest["knowledge_cutoff_utc"]).timestamp() == CLOSE
        assert archive.read("data/chart.png") == png_bytes()
        metadata = json.loads(archive.read("data/chart_metadata.json"))
        assert metadata["cutoff"] == CLOSE
        # MT5 exports project the native receipt onto the verified UTC clock.
        expected = snap["lanes"][0]
        if offset:
            expected = expected | dict(latest_bar_available_at=CLOSE)
        assert metadata["lanes"] == [expected]
    action = dict(version=1, sequence=1, quantity_eur=1000, kind="ENTRY", decision_ms=CLOSE*1000)
    assert client.post("/api/paper/plans/"+tid+"/actions", json=action).status_code == 409
    assert not db.rows("SELECT * FROM plan_paper_events")
    assert client.post("/api/trades/"+tid+"/decline", json=dict(reason="Numeric archive review")).is_success
    review = client.get("/api/learning/reviews/"+tid+"/1")
    assert review.status_code == 200, review.text
    prompt = review.json()["prompt"]
    assert prompt["cutoff"] == CLOSE
    assert [{k:b[k] for k in plotted[0]} for b in prompt["lanes"][0]["bars"]] == plotted
    assert [b["available_at"] for b in prompt["lanes"][0]["bars"]] == [b["time"]+60-offset for b in rows]
    assert prompt["lanes"][0]["partitions"] == market["partitions"]
    url = "/api/learning/reviews/"+tid+"/1"
    digest = review.json()["prompt_hash"]
    assert client.get(url).json()["prompt_hash"] == digest
    with client.offline():
        assert restarted_hash(url) == digest
    assert not db.rows("SELECT * FROM decision_review_steps")
    assessment = dict(prompt_hash=digest, assessment="Verified archive prices")
    assert client.post(url+"/assess", json=assessment).status_code == 200
    assert client.get(url).json()["prompt_hash"] == digest
    assert len(db.rows("SELECT * FROM decision_review_steps")) == 1


@pytest.mark.parametrize("bad_value", [True, "1.0", 2**53+1, 2])
def test_price_projection_does_not_coerce_invalid_or_changed_values(client, bad_value):
    rows = [dict(time=CLOSE-60, open=bad_value, high=3., low=.5, close=1.)]
    feed = "dukascopy-bi5-v2"
    pin = storage.write_partition("DUKASCOPY", feed, "EURUSD", "candles", "M1", "BID", rows)
    submitted = float(bad_value) if bad_value == 2**53+1 else 1.
    payload = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED", cutoff=CLOSE,
                   lanes=[lane(feed, [pin], [rows[0] | dict(open=submitted)])],
                   png=base64.b64encode(png_bytes()).decode())
    assert client.post("/api/chart-snapshots", json=payload).status_code == 409
    assert not db.rows("SELECT * FROM chart_snapshots")


def capture(client, lanes):
    return client.post("/api/chart-snapshots", json=dict(
        symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED", cutoff=CLOSE,
        lanes=lanes, png=base64.b64encode(png_bytes()).decode()))


@pytest.mark.parametrize("change", [
    dict(open=True), dict(open="1"), dict(open=float("inf")), dict(open=float("nan")),
    dict(open=2**53+1), dict(open=1.0000000000000002), dict(available_at=CLOSE+1), dict(closed=False),
])
def test_reject_bad_duplicate_in_either_order(client, change):
    price = float(2**53) if change.get("open") == 2**53+1 else 1.
    row = dict(time=CLOSE-60, open=price, high=price+2, low=.5, close=1., available_at=CLOSE, closed=True)
    good = storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", [row])
    bad = legacy_partition("DUKASCOPY", DUKA, "EURUSD", [row | change])
    for pins in ([good, bad], [bad, good]):
        result = capture(client, [lane(DUKA, pins, [row])])
        assert result.status_code == 409, result.text
        assert not db.rows("SELECT * FROM chart_snapshots")


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_mixed_comparison_preserves_both_pins_and_requires_both_files(client, plan, damage):
    rows = candles()
    primary = storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", rows)
    peer = [bar | dict(open=bar["open"]+1) for bar in rows]
    short = [{k: int(v) for k, v in peer[-1].items()}]
    pins = [storage.write_partition("DUKASCOPY", DUKA, "GBPUSD", "candles", "M1", "BID", batch)
            for batch in (short, peer)]
    comparison = lane(DUKA, pins, peer) | dict(role="comparison", symbol="GBPUSD")
    saved = capture(client, [lane(DUKA, [primary], rows), comparison])
    assert saved.status_code == 201, saved.text
    payload = plan | dict(timeframe="M1", snapshot_id=saved.json()["id"], knowledge_cutoff_utc=iso(CLOSE))
    trade = client.post("/api/trades", json=payload)
    assert trade.status_code == 201, trade.text
    tid = trade.json()["id"]
    assert client.post("/api/trades/"+tid+"/decline", json=dict(reason="Comparison review")).is_success
    url = "/api/learning/reviews/"+tid+"/1"
    reviewed = client.get(url).json()["prompt"]["lanes"][1]
    assert reviewed["partitions"] == comparison["partitions"]
    assert reviewed["bars"] == peer

    path = storage.MARKET_DIR / pins[0]["relative_path"]
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes()+b"changed")
    assert client.post("/api/trades", json=payload).status_code == 409
    assert client.get(url).status_code == 409
    assert len(db.rows("SELECT * FROM trades")) == 1
    assert not db.rows("SELECT * FROM decision_review_steps")


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("bad", [True, "1", None, 2**53+1, float("nan"), float("inf")])
def test_invalid_price_cannot_enter_saved_chart_or_replay(client, monkeypatch, provider, feed, offset, bad):
    freeze(monkeypatch, CLOSE+60)
    row = candles(offset)[4] | dict(open=bad)
    legacy_partition(provider, feed, "EURUSD", [row])
    responses = reads(client, provider, CLOSE)
    assert [r.status_code for r in responses] == [409, 409, 409]
    assert not db.rows("SELECT * FROM replay_sessions")


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("bad_first", [True, False])
def test_validate_price_before_discarding_equal_duplicate(client, monkeypatch, provider, feed, offset, bad_first):
    freeze(monkeypatch, CLOSE+60)
    rows = candles(offset)
    rows[4].update(open=1., low=.5)
    bad = rows[4] | dict(open=True)
    # A wider file sorts first for both the ascending and descending archive readers.
    if bad_first:
        # Both extra rows lie outside the requested interval.
        invalid = [bad | dict(time=t, available_at=t+60)
                   for t in (CLOSE+offset-660, bad["time"], CLOSE+offset)]
        valid = rows
    else:
        invalid, valid = [bad], rows
    legacy_partition(provider, feed, "EURUSD", invalid)
    storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", valid)
    responses = reads(client, provider, CLOSE)
    assert [r.status_code for r in responses] == [409, 409, 409]
    assert not db.rows("SELECT * FROM replay_sessions")
    # The bad duplicate is outside this shorter selection, even if its file overlaps.
    earlier = reads(client, provider, CLOSE-360)
    assert [r.status_code for r in earlier] == [200, 201, 201]
    for response in earlier:
        data = response.json()
        assert [b["time"] for b in data.get("market", data)["candles"]] == [b["time"] for b in rows[:4]]


@pytest.mark.parametrize("bad", [True, "1", 2**53+1])
def test_uploaded_prices_must_not_coerce_to_pinned_price(client, bad):
    price = float(bad)
    row = dict(time=CLOSE-60, open=price, high=price+2, low=.5, close=1.)
    pin = storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", [row])
    result = capture(client, [lane(DUKA, [pin], [row | dict(open=bad)])])
    assert result.status_code == 422
    assert not db.rows("SELECT * FROM chart_snapshots")


@pytest.mark.parametrize("native", [False, True])
def test_legacy_replay_with_invalid_price_cannot_reopen(client, monkeypatch, native):
    freeze(monkeypatch, CLOSE+60)
    storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", candles())
    request = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED",
                   start=CLOSE-600, end=CLOSE, range_domain="UTC")
    if native:
        request["window_bars"] = 5000
    original = client.post(URL, json=request)
    assert original.status_code == 201, original.text
    session_id = original.json()["id"]
    session = json.loads(db.one("SELECT payload FROM replay_sessions WHERE id=?", (session_id,))["payload"])
    session["market"]["candles"][-1]["close"] = True
    encoded = json.dumps(session, sort_keys=True, separators=(",", ":"))
    legacy_id = hashlib.sha256(encoded.encode()).hexdigest()
    with db.transaction() as conn:
        conn.execute("INSERT INTO replay_sessions VALUES(?,?,?,?,?,?)",
                     (legacy_id, "EURUSD", "M1", "DUKASCOPY_SAVED", encoded, iso(CLOSE+60)))
    assert client.get(URL+"/"+legacy_id).status_code == 409
    assert db.one("SELECT payload FROM replay_sessions WHERE id=?", (legacy_id,))["payload"] == encoded
    assert client.get(URL+"/"+session_id).status_code == 200
