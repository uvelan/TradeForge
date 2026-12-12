import base64

import pytest

from research_backend.app import db, main, saved_history, storage
from test_same_day_replay import CLOSE, clock, png_bytes, iso

DUKA = "dukascopy-bi5-v2"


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
        if side == role:
            if "closed" in change:
                for bar in bars:
                    bar["closed"] = True
            bars[-1].update(change)
        if type(bars[-1]["available_at"]) in (str,bool):
            bars = bars[-1:]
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
