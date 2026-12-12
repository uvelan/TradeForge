"""Public preview checks against controlled UTC ticks and unchanged source exports."""
from dataclasses import replace

from test_tick_recording import CONFIG, FEED, NOW, PARAMS, URL, db, event, rec, store

MINUTE = 60_000
BASE = NOW // 300_000 * 300_000


def begin(monkeypatch, start, minutes):
    clock = [start]
    monkeypatch.setattr(rec, "now_ms", lambda: clock[0])
    monkeypatch.setattr(store, "time_ns", lambda: clock[0]*1_000_000)
    return rec.claim(CONFIG.model_copy(update={"minutes":minutes})), clock


def test_market_order_ties_late_tick_exact_boundaries_and_gaps(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 5)
    path = URL+"/"+key
    early = replace(event(BASE+28_500, bid=1.08), ask=1.15)
    tie = replace(event(BASE+29_000, bid=1.10), ask=1.14)
    same = replace(tie, ordinal=1)
    last = replace(tie, ordinal=2, bid=1.09, ask=1.12)
    peer = event(BASE+31_000, "GBPUSD", bid=1.01)
    boundary = replace(event(BASE+MINUTE, bid=1.11), ask=1.18)
    tail = event(BASE+5*MINUTE-1)
    for i in range(1,11):
        clock[0] += 30_000
        w = store.next_window(key, clock[0])
        rows = [t for t in (early,tie,same,last,peer,boundary,tail)
                if w.start <= t.market_utc_ms < w.end and (t != early or i > 1)]
        assert store.commit(w, FEED, rows) == (i < 10)
    original = client.get(path+"/download").content
    url = path+"/candles?symbol=EURUSD"
    data = client.get(url).json()
    assert data["tick_count"] == 6 and data["coverage_verified"] is False
    assert data["through_exclusive_ms"] == BASE + 5*MINUTE
    a,b,c,d,e = data["slots"]
    assert a["tick_count"] == 4 and a["late_count"] == 1 and a["status"] == "OBSERVED"
    assert a["bid"] == dict(open=1.08, high=1.10, low=1.08, close=1.09)
    assert a["ask"] == dict(open=1.15, high=1.15, low=1.12, close=1.12)
    assert b["open_ms"] == BASE+MINUTE and b["bid"]["open"] == 1.11
    for empty in (c,d):
        assert empty["status"] == "EMPTY" and empty["tick_count"] == 0
        assert empty["bid"] is empty["ask"] is None
    assert e["tick_count"] == 1
    bar, = client.get(url+"&timeframe=M5").json()["slots"]
    assert bar["status"] == "PARTIAL" and not bar["clipped"]
    assert bar["minutes_with_ticks"] == 3 and bar["tick_count"] == 6
    assert bar["bid"]["close"] == 1.12 and bar["ask"]["high"] == 1.18
    assert client.get(path+"/candles?symbol=GBPUSD").json()["tick_count"] == 1
    db.initialize()
    assert client.get(url).json() == data
    assert client.get(path+"/download").content == original
    assert not db.rows("SELECT * FROM datasets") and not db.rows("SELECT * FROM plan_paper_events")


def test_no_live_sample_or_unread_projection(client, monkeypatch):
    root, clock = begin(monkeypatch, BASE+500, 1)
    path = URL+"/"+root+"/candles?symbol=EURUSD"
    assert client.get(path).status_code == 409
    clock[0] += 1000
    assert store.commit(store.next_window(root,clock[0]),FEED,[event(BASE+510)])
    clock[0] += 10_000
    rec.finish(root,"STOPPED")
    data = client.get(path).json()
    bar, = data["slots"]
    assert bar["clipped"] and bar["status"] == "PARTIAL"
    assert data["through_exclusive_ms"] == BASE+1500
    assert client.get(path+"&timeframe=M15").status_code == 422
    assert client.get(path.replace("EURUSD","eurusd")).status_code == 422
    assert client.get(URL+"/missing/candles?symbol=EURUSD").status_code == 404
    child = rec.claim(None, root)
    assert not store.commit(store.next_window(child,clock[0]),FEED,[event(BASE+1550)])
    linked = client.get(path.replace(root,child)).json()
    assert linked["parent_id"] == root and linked["from_ms"] == data["through_exclusive_ms"]
    assert linked["tick_count"] == 1 and client.get(path).json() == data
    sample = rec.claim(rec.RecordingConfig(**PARAMS))
    rec.finish(sample, "STOPPED")
    assert client.get(path.replace(root,sample)).status_code == 409


def test_empty_and_no_committed_read_are_distinct(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE+1, 1)
    url = URL+"/"+key+"/candles?symbol=EURUSD"
    rec.finish(key,"STOPPED")
    assert client.get(url).json()["slots"] == []
    other = rec.claim(CONFIG)
    clock[0]+=1000
    assert store.commit(store.next_window(other,clock[0]), FEED, [])
    rec.finish(other,"STOPPED")
    empty, = client.get(url.replace(key,other)).json()["slots"]
    assert empty["status"] == "EMPTY" and empty["clipped"] and empty["bid"] is None


def test_five_observed_minutes_and_next_exclusive_bucket(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 6)
    events = [event(BASE+i*MINUTE, bid=1.05+i/100) for i in range(6)]
    for _ in range(12):
        clock[0] += 30_000
        w = store.next_window(key, clock[0])
        store.commit(w, FEED, [t for t in events if w.start <= t.market_utc_ms < w.end])
    response = client.get(URL+"/"+key+"/candles?symbol=EURUSD&timeframe=M5").json()
    first,last = response["slots"]
    assert first["status"] == "OBSERVED" and first["minutes_with_ticks"] == 5
    assert first["bid"]["open"] == events[0].bid and first["bid"]["close"] == events[4].bid
    assert last["clipped"] and last["tick_count"] == 1
    assert last["bid"]["open"] == events[5].bid
    assert response["coverage_verified"] is False
