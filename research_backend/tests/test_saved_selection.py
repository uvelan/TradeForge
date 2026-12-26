import base64

import pytest

from research_backend.app import db, main, saved_history, storage
from test_same_day_replay import CLOSE, clock, png_bytes, iso

DUKA = "dukascopy-bi5-v2"


def legacy_partition(provider, feed, symbol, bars):
    """Publish the original malformed bytes without using the new writer's type checks."""
    import pyarrow as pa
    from tradeforge.publication import encoded_partition

    with encoded_partition(pa.Table.from_pylist(bars), None) as (spool, digest):
        return storage.publish_encoded_partition(provider, feed, symbol, "candles", "M1", "BID",
                                                 bars, spool, digest, connection=None)


def candles(offset=0):
    return [dict(time=CLOSE+offset-600+i*60, open=16.+i, high=17.+i, low=15.+i, close=16.+i,
                 available_at=CLOSE+offset-540+i*60) for i in range(10)]


def freeze(monkeypatch, now):
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(now))


@pytest.mark.parametrize("role", ["primary", "comparison"])
@pytest.mark.parametrize("change,status", [
    (dict(available_at=CLOSE-45),409), (dict(closed=False),409),
    (dict(available_at=True),409), (dict(available_at="bad"),409),
    (dict(available_at=CLOSE+1),409), ({},201), (dict(available_at=None),201)])
def test_selected_receipt(client, monkeypatch, role, change, status):
    freeze(monkeypatch, CLOSE+60)
    lanes = []
    for side, symbol in [("primary","EURUSD"), ("comparison","GBPUSD")]:
        bars = candles()
        if side != role:
            bars = bars[:-1]
        if side == role:
            if "closed" in change:
                for bar in bars:
                    bar["closed"] = True
            bars[-1].update(change)
        if type(bars[-1]["available_at"]) in (str,bool):
            bars = bars[-1:]
            pin = legacy_partition("DUKASCOPY", DUKA, symbol, bars)
        else:
            pin = storage.write_partition("DUKASCOPY", DUKA, symbol, "candles","M1","BID",bars)
        lanes.append(dict(role=side,symbol=symbol,timeframe="M1",feed_id=DUKA,price_basis="BID",
                          partitions=[{k:pin[k] for k in ("id","sha256")}],bars=bars))
        if side == role:
            break
    payload = dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",lanes=lanes,
                   cutoff=min(CLOSE,change["available_at"]) if type(change.get("available_at")) is int else CLOSE,
                   png=base64.b64encode(png_bytes()).decode())
    response = client.post("/api/chart-snapshots",json=payload)
    print(role,pin["id"],response.status_code)
    assert response.status_code == status, response.text
    assert len(db.rows("SELECT id FROM chart_snapshots")) == int(status == 201)


def test_invalid_legacy_evidence(client, plan):
    import json
    from hashlib import sha256

    bars = candles()
    bars[-1]["available_at"] = CLOSE-45
    pin = storage.write_partition("DUKASCOPY",DUKA,"EURUSD","candles","M1","BID",bars)
    values = [{k:b[k] for k in ("time","open","high","low","close")} for b in bars]
    digest = sha256(json.dumps(values,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    lane = dict(role="primary",symbol="EURUSD",timeframe="M1",feed_id=DUKA,price_basis="BID",
                partitions=[{k:pin[k] for k in ("id","sha256")}],ohlc_sha256=digest,
                bar_times=[bar["time"] for bar in bars],last_bar=values[-1])
    raw = json.dumps(dict(symbol="EURUSD",timeframe="M1",source="DUKASCOPY_SAVED",
                          cutoff=CLOSE,lanes=[lane],lane_schema_version=1))
    image = png_bytes()
    sid = sha256(raw.encode()+image).hexdigest()
    payload = plan|dict(timeframe="M1",knowledge_cutoff_utc=iso(CLOSE))
    tid = "legacy"
    with db.transaction() as catalog:
        catalog.execute("INSERT INTO chart_snapshots VALUES(?,?,?,?)",(sid,raw,image,iso(CLOSE)))
        catalog.execute("INSERT INTO trades VALUES(?,?,?,?,?,?)",(tid,"EURUSD","BUY","PLANNED",iso(CLOSE),iso(CLOSE)))
        catalog.execute("INSERT INTO plan_versions VALUES(?,?,?,?,?)",
                        ("p1",tid,1,json.dumps(payload|dict(snapshot_id=sid)),iso(CLOSE)))
        catalog.execute("INSERT INTO trade_events VALUES(?,?,?,?,?,?)",("e1",tid,1,"PLAN_CREATED","{}",iso(CLOSE)))
    assert client.post("/api/trades",json=payload|dict(snapshot_id=sid)).status_code==409
    assert client.post("/api/ai/exports/"+tid).status_code==409
    assert client.post("/api/trades/"+tid+"/decline",json=dict(reason="Legacy fixture")).is_success
    url = "/api/learning/reviews/"+tid+"/1"
    assert client.get(url).status_code==409
    assert client.post(url+"/assess",json=dict(prompt_hash="a"*64,assessment="Reject invalid chart")).status_code==409
    assert not db.rows("SELECT * FROM decision_review_steps")
    assert len(db.rows("SELECT * FROM plan_versions"))==1
    assert db.one("SELECT metadata,png FROM chart_snapshots WHERE id=?",(sid,))==dict(metadata=raw,png=image)


@pytest.mark.parametrize("count",[9,10])
def test_delayed_selection_restart(client, plan, count):
    import os
    import subprocess
    import sys

    bars = candles()
    bars[-1]["available_at"] = CLOSE+60
    pin = storage.write_partition("DUKASCOPY",DUKA,"EURUSD","candles","M1","BID",bars)
    lane = dict(role="primary",symbol="EURUSD",timeframe="M1",feed_id=DUKA,price_basis="BID",
                partitions=[{k:pin[k] for k in ("id","sha256")}],bars=bars)
    snapshot = client.post("/api/chart-snapshots", json=dict(symbol="EURUSD",source="DUKASCOPY_SAVED",
        timeframe="M1",cutoff=CLOSE+60,lanes=[lane],png=base64.b64encode(png_bytes()).decode()))
    assert snapshot.status_code==201
    cutoff = CLOSE+60 if count==10 else CLOSE
    saved = client.post("/api/trades",json=plan|dict(timeframe="M1",knowledge_cutoff_utc=iso(cutoff),
                                                    snapshot_id=snapshot.json()["id"]))
    assert saved.status_code==201
    tid = saved.json()["id"]
    if count==10:
        assert client.post("/api/ai/exports/"+tid).status_code==201
    assert client.post("/api/trades/"+tid+"/decline",json=dict(reason="Delayed selection fixture")).is_success
    url = "/api/learning/reviews/"+tid+"/1"
    review = client.get(url).json()
    assert review["prompt"]["lanes"][0]["bars"]==bars[:count]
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
    def reopen():
        with client.offline():
            return subprocess.check_output([sys.executable,"-c",script,str(db.DATABASE),str(storage.MARKET_DIR),url],
                env={**os.environ,"TRADEFORGE_DATA_DIR":str(db.DATABASE.parent)},text=True).strip().splitlines()[-1]
    assert reopen()==review["prompt_hash"]
    assert not db.rows("SELECT * FROM decision_review_steps")
    assert client.post(url+"/assess",json=dict(prompt_hash=review["prompt_hash"],assessment="Reviewed")).status_code==200
    assert reopen()==review["prompt_hash"]
    assert len(db.rows("SELECT * FROM decision_review_steps"))==1


@pytest.mark.parametrize("provider,offset", [("DUKASCOPY", 0), ("MT5", 7200)])
@pytest.mark.parametrize("field", ["closed", "available_at"])
def test_late_optional_column_survives_publication(client, monkeypatch, provider, offset, field):
    from test_same_day_replay import FEED

    freeze(monkeypatch, CLOSE + 60)
    bars = candles(offset)
    if field == "closed":
        bars[-1]["closed"] = False
    else:
        for bar in bars[:-1]:
            del bar["available_at"]
        bars[-1]["available_at"] = CLOSE + offset + 60
    pin = storage.write_partition(provider, FEED if offset else DUKA, "EURUSD", "candles", "M1", "BID", bars)
    archived = storage.read_partition(db.one("SELECT * FROM datasets WHERE id=?", (pin["id"],)))
    args = dict(source=provider+"_SAVED", symbol="EURUSD", timeframe="M1",
                range_domain="UTC", start=CLOSE-600, end=CLOSE)
    for end, count in [(CLOSE, 9), (CLOSE+60, 9 if field == "closed" else 10)]:
        request = args | dict(end=end)
        responses = [
            client.get("/api/market/candles", params=request),
            client.post("/api/replay/sessions", json=request),
            client.post("/api/replay/sessions", json=request | dict(window_bars=5000)),
        ]
        for response in responses:
            assert response.is_success, response.text
            pane = response.json().get("market", response.json())
            assert [bar["time"] for bar in pane["candles"]] == [bar["time"] for bar in bars[:count]]
    assert archived[-1][field] == bars[-1][field]


@pytest.mark.parametrize("provider,offset", [("DUKASCOPY", 0), ("MT5", 7200)])
@pytest.mark.parametrize("conflicting", [True, False])
def test_selected_overlap_receipts_match_before_snapshot_insert(client, monkeypatch, provider, offset, conflicting):
    from test_same_day_replay import FEED

    freeze(monkeypatch, CLOSE + 60)
    bars = candles(offset)
    second = bars[-1] | dict(available_at=CLOSE+offset+(60 if conflicting else 0))
    feed = FEED if offset else DUKA
    pins = [storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", rows)
            for rows in (bars, [second])]
    lane = dict(role="primary", symbol="EURUSD", timeframe="M1", feed_id=feed, price_basis="BID",
                partitions=[{k:p[k] for k in ("id", "sha256")} for p in pins],
                bars=[{k:b[k] for k in ("time","open","high","low","close")} for b in bars])
    request = dict(symbol="EURUSD", timeframe="M1", source=provider+"_SAVED", lanes=[lane],
                   cutoff=CLOSE+offset+60, png=base64.b64encode(png_bytes()).decode())
    response = client.post("/api/chart-snapshots", json=request)
    assert response.status_code == (409 if conflicting else 201), response.text
    assert len(db.rows("SELECT id FROM chart_snapshots")) == (0 if conflicting else 1)


@pytest.mark.parametrize("field,value", [
    ("closed", "false"), ("closed", 1), ("closed", None),
    ("available_at", True), ("available_at", "bad"), ("available_at", 1.5)])
def test_invalid_before_publication_and_in_legacy_file(client, monkeypatch, field, value):
    freeze(monkeypatch, CLOSE+60)
    bars = candles()
    bars[-1][field] = value
    with pytest.raises(ValueError, match=field):
        storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", bars)
    assert not db.rows("SELECT * FROM datasets")
    pin = legacy_partition("DUKASCOPY", DUKA, "EURUSD", bars[-1:])
    archived = storage.read_partition(db.one("SELECT * FROM datasets WHERE id=?", (pin["id"],)))
    assert archived == bars[-1:]
    args = dict(source="DUKASCOPY_SAVED", symbol="EURUSD", timeframe="M1",
                range_domain="UTC", start=CLOSE-600, end=CLOSE+60)
    for response in (client.get("/api/market/candles", params=args),
                     client.post("/api/replay/sessions", json=args),
                     client.post("/api/replay/sessions", json=args | dict(window_bars=5000))):
        assert response.status_code == 409
        assert "X-Replay-Error" not in response.headers
    assert not db.rows("SELECT * FROM replay_sessions")


@pytest.mark.parametrize("index", [0, 4, 9])
def test_optional_fields_in_any_row(client, index):
    bars = candles()
    for bar in bars:
        del bar["available_at"]
    bars[index].update(closed=True, available_at=bars[index]["time"]+61)
    def write(rows):
        return storage.write_partition("DUKASCOPY", DUKA, "EURUSD", "candles", "M1", "BID", rows)
    pin = write(bars[::-1])
    archived = storage.read_partition(db.one("SELECT * FROM datasets WHERE id=?", (pin["id"],)))
    assert archived == [dict(closed=True, available_at=None) | bar for bar in bars]
    assert write(bars)["id"] == pin["id"]
    assert legacy_partition("DUKASCOPY", DUKA, "EURUSD", archived)["id"] == pin["id"]


@pytest.mark.parametrize("role", ["primary","comparison"])
@pytest.mark.parametrize("conflict", ["receipt","closed",None])
def test_overlap_both_orders(client, plan, role, conflict):
    lanes = []
    for side,symbol in (("primary","EURUSD"),("comparison","GBPUSD")):
        rows = [dict(bar,closed=True) for bar in candles()]
        sources = [rows]
        if side == role:
            change = {"receipt":dict(available_at=CLOSE+60),"closed":dict(closed=False),None:{}}[conflict]
            sources.append([rows[-1] | change])
        pins = [storage.write_partition("DUKASCOPY",DUKA,symbol,"candles","M1","BID",part) for part in sources]
        for pin, original in zip(pins,sources,strict=True):
            assert storage.read_partition(db.one("SELECT * FROM datasets WHERE id=?", (pin["id"],))) == original
        lanes.append(dict(role=side,symbol=symbol,timeframe="M1",feed_id=DUKA,price_basis="BID",
                          partitions=[{k:p[k] for k in ("id","sha256")} for p in pins],bars=rows))
        if side == role:
            break
    request = dict(symbol="EURUSD",source="DUKASCOPY_SAVED",timeframe="M1",cutoff=CLOSE+60,
                   lanes=lanes,png=base64.b64encode(png_bytes()).decode())
    for _ in range(2):
        result = client.post("/api/chart-snapshots",json=request)
        if conflict:
            assert result.status_code==409
            for table in ("chart_snapshots","plan_versions","decision_review_steps"):
                assert not db.rows("SELECT * FROM "+table)
        else:
            assert result.status_code==201
            sid = result.json()["id"]
            assert client.post("/api/chart-snapshots",json=request).json()["id"]==sid
            saved = client.post("/api/trades",json=plan | dict(snapshot_id=sid,timeframe="M1",
                                                               knowledge_cutoff_utc=iso(CLOSE+60)))
            assert saved.status_code==201
            tid = saved.json()["id"]
            assert client.post("/api/trades/"+tid+"/decline",json=dict(reason="Duplicate pins")).is_success
            lane = client.get("/api/learning/reviews/"+tid+"/1").json()["prompt"]["lanes"][-1]
            assert lane["partitions"]==lanes[-1]["partitions"]
            assert lane["bars"]==candles()
        lanes[-1]["partitions"].reverse()
