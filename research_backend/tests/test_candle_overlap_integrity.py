"""Combine mixed optional fields with overlapping pins in an isolated archive."""
import base64

import pytest

from test_saved_selection import DUKA, candles, freeze, legacy_partition
from test_same_day_replay import CLOSE, FEED, URL, db, iso, png_bytes, storage

PROVIDERS = [("DUKASCOPY", DUKA, 0), ("MT5", FEED, 7200)]


def reads(client, provider, end):
    request = dict(symbol="EURUSD", source=provider+"_SAVED", timeframe="M1",
                   range_domain="UTC", start=CLOSE-600, end=end)
    return [client.get("/api/market/candles", params=request),
            client.post(URL, json=request),
            client.post(URL, json=request | dict(window_bars=5000))]


def capture(client, provider, feed, offset, pins, rows):
    lane = dict(role="primary", symbol="EURUSD", timeframe="M1", feed_id=feed,
                price_basis="BID", partitions=[{k:p[k] for k in ("id","sha256")} for p in pins],
                bars=[{k:b[k] for k in ("time","open","high","low","close")} for b in rows])
    return client.post("/api/chart-snapshots", json=dict(
        symbol="EURUSD", source=provider+"_SAVED", timeframe="M1", cutoff=CLOSE+offset-60,
        lanes=[lane], png=base64.b64encode(png_bytes()).decode()))


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("field", ["closed", "available_at"])
def test_inferred_defaults_cannot_create_conflicting_pins(client, monkeypatch, plan, provider, feed, offset, field):
    freeze(monkeypatch, CLOSE+60)
    rows = candles(offset)
    for bar in rows:
        del bar["available_at"]
    rows[-1][field] = False if field == "closed" else CLOSE+offset+60
    # The first open has identical input in both files. Only A has optional
    # metadata on its tenth row, causing Arrow to materialize defaults on row 1.
    pins = [storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", batch)
            for batch in (rows, rows[:1])]
    for end, count in [(CLOSE, 9), (CLOSE+60, 10 if field == "available_at" else 9)]:
        responses = reads(client, provider, end)
        assert [r.status_code for r in responses] == [200, 201, 201], [r.text[:130] for r in responses]
        for response in responses:
            data = response.json()
            pane = data.get("market", data)
            assert [b["time"] for b in pane["candles"]] == [b["time"] for b in rows[:count]]
            assert {p["id"] for p in pane["partitions"]} == {p["id"] for p in pins}
            assert pane["coverage"]["duplicate_bars"] == 1
            if count == 10:
                assert pane["candles"][-1]["available_at"] == CLOSE+offset+60
    for ordered in (pins, pins[::-1]):
        snap = capture(client, provider, feed, offset, ordered, rows[:9])
        assert snap.status_code == 201, snap.text
        trade = client.post("/api/trades", json=plan | dict(
            timeframe="M1", snapshot_id=snap.json()["id"], knowledge_cutoff_utc=iso(CLOSE-60)))
        assert trade.status_code == 201, trade.text
        tid = trade.json()["id"]
        assert client.post("/api/trades/"+tid+"/decline", json=dict(reason="Overlap review")).is_success
        review = client.get("/api/learning/reviews/"+tid+"/1")
        assert review.is_success, review.text
        lane = review.json()["prompt"]["lanes"][0]
        assert [b["time"] for b in lane["bars"]] == [b["time"] for b in rows[:9]]
        assert [b["available_at"] for b in lane["bars"]] == [CLOSE-540+i*60 for i in range(9)]
    assert not db.rows("SELECT * FROM decision_review_steps")


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("case", [
    "integer_flag", "float_receipt", "changed_receipt", "changed_price", "modeled_receipt", "identical",
])
def test_validate_duplicate_before_comparison(client, monkeypatch, provider, feed, offset, case):
    freeze(monkeypatch, CLOSE+60)
    rows = [dict(b, closed=True) for b in candles(offset)]
    # The valid wider partition sorts first in both readers.
    other = rows[4].copy()
    if case == "integer_flag":
        other["closed"] = 1
    elif case == "float_receipt":
        other["available_at"] = float(other["available_at"])
    elif case == "changed_receipt":
        other["available_at"] += 1
    elif case == "changed_price":
        other["open"] += 0.5
    elif case == "modeled_receipt":
        # The nominal close is numerically equal but has a different evidence basis.
        del other["available_at"]
    a = storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", rows)
    b = legacy_partition(provider, feed, "EURUSD", [other])
    responses = reads(client, provider, CLOSE) + [
        capture(client, provider, feed, offset, [a, b], rows[:9])]
    if case == "identical":
        assert [r.status_code for r in responses] == [200, 201, 201, 201]
        return
    assert [r.status_code for r in responses] == [409]*4
    assert all("X-Replay-Error" not in r.headers for r in responses)
    assert not db.rows("SELECT * FROM replay_sessions")
    assert not db.rows("SELECT * FROM chart_snapshots")


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("case", ["integer_flag", "float_receipt"])
def test_invalid_wider_partition_first(client, monkeypatch, provider, feed, offset, case):
    freeze(monkeypatch, CLOSE+60)
    rows = [dict(b, closed=True) for b in candles(offset)]
    # Span both edges so this file sorts first by first_time ASC and last_time DESC.
    malformed = []
    for delta in (-660, -360, 60):
        bar = dict(rows[4], time=CLOSE+offset+delta, available_at=CLOSE+offset+delta+60)
        if case == "integer_flag":
            bar["closed"] = 1
        else:
            bar["available_at"] = float(bar["available_at"])
        malformed.append(bar)
    bad = legacy_partition(provider, feed, "EURUSD", malformed)
    good = storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", rows)
    replies = reads(client, provider, CLOSE)
    for pins in ([bad, good], [good, bad]):
        replies.append(capture(client, provider, feed, offset, pins, rows[:9]))
    assert [r.status_code for r in replies] == [409]*5
    assert all("X-Replay-Error" not in r.headers for r in replies)
    assert not db.rows("SELECT * FROM replay_sessions")
    assert not db.rows("SELECT * FROM chart_snapshots")
    # The bad duplicate at 10:24 is outside this exclusive end. Still verify its file.
    for response in reads(client, provider, CLOSE-360):
        assert response.is_success, response.text
        pane = response.json().get("market", response.json())
        assert [b["time"] for b in pane["candles"]] == [b["time"] for b in rows[:4]]


@pytest.mark.parametrize("provider,feed,offset", PROVIDERS)
@pytest.mark.parametrize("corrupt", [False, True])
def test_comparison_lane_defaults(client, monkeypatch, plan, provider, feed, offset, corrupt):
    freeze(monkeypatch, CLOSE+60)
    rows = candles(offset)
    primary = storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", rows)
    peer = [dict(b, open=b["open"]+.25) for b in rows]
    for b in peer:
        del b["available_at"]
    peer[-1]["closed"] = False
    wide = storage.write_partition(provider, feed, "GBPUSD", "candles", "M1", "BID", peer)
    short = legacy_partition(provider, feed, "GBPUSD", [peer[0] | ({"closed":1} if corrupt else {})])

    def lane(role, symbol, pins, bars):
        return dict(role=role, symbol=symbol, timeframe="M1", feed_id=feed, price_basis="BID",
                    partitions=[{k:p[k] for k in ("id","sha256")} for p in pins], bars=bars[:9])

    for pins in ([wide,short], [short,wide]):
        lanes = [lane("primary","EURUSD",[primary],rows), lane("comparison","GBPUSD",pins,peer)]
        result = client.post("/api/chart-snapshots", json=dict(
            symbol="EURUSD", source=provider+"_SAVED", timeframe="M1", cutoff=CLOSE+offset-60,
            lanes=lanes, png=base64.b64encode(png_bytes()).decode()))
        if corrupt:
            assert result.status_code == 409
            assert not db.rows("SELECT * FROM chart_snapshots")
            continue
        assert result.status_code == 201, result.text
        trade = client.post("/api/trades", json=plan | dict(
            timeframe="M1", snapshot_id=result.json()["id"], knowledge_cutoff_utc=iso(CLOSE-60)))
        assert trade.status_code == 201, trade.text
        tid = trade.json()["id"]
        assert client.post("/api/trades/"+tid+"/decline", json=dict(reason="Comparison overlap")).is_success
        review = client.get("/api/learning/reviews/"+tid+"/1")
        assert review.status_code == 200, review.text
        for source, plotted, expected in zip(lanes, review.json()["prompt"]["lanes"], (rows,peer), strict=True):
            assert plotted["partitions"] == source["partitions"]
            assert [{k:b[k] for k in ("time","open","high","low","close","available_at")}
                    for b in plotted["bars"]] == [b | dict(available_at=b["time"]+60-offset) for b in expected[:9]]
