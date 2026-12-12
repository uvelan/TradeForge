"""Deterministic MT5 history, SQLite checkpoint and recovery tests without a terminal."""
from dataclasses import replace
from datetime import UTC, datetime
import json
import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from research_backend.app import db, quote_recording as rec, tick_capture as store, tick_history as mt
from test_quote_recording import NOW, PARAMS, URL, terminal, wait_for

CONFIG = rec.RecordingConfig(**PARAMS, mode="TICKS")
FEED = "mt5-34f7bdfcb4b6"
OFFSET = 7_200_000


def event(ms, symbol="EURUSD", ordinal=0, bid=1.12):
    return mt.Tick(symbol, ms, ms+OFFSET, ms+500, ordinal, bid, 1.13, 0., 7, 7.25, 6)


def raw(ms, **changes):
    return dict(time_msc=ms+OFFSET, bid=1.12, ask=1.13, flags=6, last=0., volume=7,
                volume_real=7.25) | changes


def bridge(monkeypatch, rows):
    adapter = terminal(monkeypatch)
    adapter.COPY_TICKS_ALL = -1
    adapter.terminal_info = lambda: SimpleNamespace(connected=True)
    adapter.copy_ticks_range = lambda symbol, left, right, flags: rows
    return adapter


def test_terminal_range_boundary_ties_and_clock(monkeypatch):
    rows = [raw(NOW-1), raw(NOW), raw(NOW), raw(NOW+999), raw(NOW+1000)]
    array = np.array([tuple(r.values()) for r in rows], dtype=[
        ("time_msc","i8"),("bid","f8"),("ask","f8"),("flags","u4"),("last","f8"),
        ("volume","u8"),("volume_real","f8")])
    adapter = bridge(monkeypatch, array)
    def copy(symbol, left, right, flags):
        assert int(left.timestamp()) == (NOW+OFFSET)//1000
        assert int(right.timestamp()) == (NOW+OFFSET)//1000+2
        assert flags == adapter.COPY_TICKS_ALL
        return array
    adapter.copy_ticks_range = copy
    feed, ticks = mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, None)
    assert feed == FEED
    assert [t.market_utc_ms for t in ticks] == [NOW]*4 + [NOW+999]*2
    assert [t.ordinal for t in ticks] == [0,1,0,1,0,0]
    assert ticks[0].values == event(NOW).values
    assert ticks[0].received_utc_ms == ticks[1].received_utc_ms


@pytest.mark.parametrize("bad", [dict(bid=float("nan")), dict(ask=1.), dict(bid=0),
                                  dict(flags=True), dict(volume=-1), dict(time_msc=0)])
def test_invalid_history_rejected(monkeypatch, bad):
    bridge(monkeypatch, [raw(NOW, **bad)])
    with pytest.raises(mt.TickIntegrityError):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, FEED)


def test_unavailable_unknown_clock_and_changed_feed(monkeypatch):
    adapter = bridge(monkeypatch, None)
    with pytest.raises(RuntimeError):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, FEED)
    adapter.copy_ticks_range = lambda *args: [raw(NOW+1), raw(NOW)]
    with pytest.raises(mt.TickIntegrityError, match="UNORDERED"):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, FEED)
    adapter.account_info = lambda: SimpleNamespace(server="Unknown")
    with pytest.raises(mt.TickIntegrityError, match="UNVERIFIED"):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, None)
    with pytest.raises(mt.FeedChanged):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, FEED)
    ambiguous = int(datetime(2026,10,25,0,30,tzinfo=UTC).timestamp()*1000)
    with pytest.raises(mt.TickIntegrityError, match="AMBIGUOUS"):
        mt._bounds(FEED, ambiguous, ambiguous+1000)


def test_disconnected_terminal_is_not_empty_market(monkeypatch):
    adapter = bridge(monkeypatch, [])
    states = iter([True, False])
    adapter.terminal_info = lambda: SimpleNamespace(connected=next(states))
    with pytest.raises(RuntimeError, match="disconnected"):
        mt.read_ticks(CONFIG.symbols, NOW, NOW+1000, FEED)


@pytest.fixture
def session(client):
    key = rec.claim(CONFIG)
    start = rec.detail(key)["started_ms"]
    return key, start


def test_overlap_late_arrival_retry_and_export(session, client):
    key, start = session
    path = URL+"/"+key
    first = store.next_window(key, start+1000)
    events = [event(start+200), event(start+200,ordinal=1), event(start+700,"GBPUSD")]
    assert store.commit(first, FEED, events)
    assert not store.commit(first, FEED, events)
    failure = store.next_window(key, start+2000)
    assert store.commit(failure, None, [], "SOURCE_UNAVAILABLE")
    pending = rec.detail(key)["ticks"]
    assert pending["cursor_ms"] == start+1000 and pending["retries"] == 1
    second = store.next_window(key, start+3000)
    assert second.start == start and second.retry
    additions = [event(start+500), event(start+1500,"GBPUSD"),event(start+2000)]
    batch = sorted([replace(t,received_utc_ms=start+3100) for t in events]+additions, key=lambda t:t.market_utc_ms)
    assert store.commit(second, FEED, batch)
    assert client.post(URL, json=PARAMS).status_code == 409
    assert client.get(path+"/download").status_code == 409
    assert client.post(path+"/recover").status_code == 409
    assert client.get(path+"/samples").status_code == 409
    assert client.get(path+"/ticks?limit=1001").status_code == 422
    windows = client.get(path+"/windows").json()["items"]
    assert [w["status"] for w in windows] == ["READ","SOURCE_UNAVAILABLE","RECOVERED"]
    rows = client.get(path+"/ticks?limit=3").json()
    assert rows["next_cursor"] == 3
    ticks = rows["items"]+client.get(path+"/ticks?after=3").json()["items"]
    assert [r["sequence"] for r in ticks] == list(range(1,7))
    assert [r["late"] for r in ticks] == [0,0,0,1,0,0]
    assert ticks[0]["received_utc_ms"] == events[0].received_utc_ms
    info = client.post(path+"/stop").json()
    assert info["ticks"]["duplicates"] == 3 and info["ticks"]["recovered_windows"] == 1
    assert len(info["latest"]) == 2
    original = client.get(path+"/download").content
    header, *exported = map(json.loads, original.splitlines())
    assert header["format"] == "tradeforge.ticks.v1" and exported == ticks
    db.initialize()
    assert client.get(path+"/download").content == original
    for table in ("recorded_ticks","tick_windows"):
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(f"DELETE FROM {table}")
    for table in ("quote_samples","datasets","plan_paper_events"):
        assert not db.rows(f"SELECT * FROM {table}")


@pytest.mark.parametrize("conflict", ["price","flag","missing","feed"])
def test_revised_tick_cannot_silently_replace_evidence(session, conflict):
    key, start = session
    first = event(start)
    assert store.commit(store.next_window(key,start+1000), FEED, [first])
    feed = "new-feed" if conflict=="feed" else FEED
    changed = {"price":[replace(first,bid=1.11)],"flag":[replace(first,flags=7)],"missing":[],"feed":[first]}
    assert not store.commit(store.next_window(key,start+2000),feed,changed[conflict]+[event(start+1010)])
    result = rec.detail(key)
    assert result["reason"] == ("FEED_CHANGED" if conflict=="feed" else "HISTORY_CHANGED")
    assert result["samples"] == 1 and result["ticks"]["cursor_ms"] == start+1000


def test_rollback_on_duplicate_key_and_late_stop(session):
    key, start = session
    window = store.next_window(key,start+60000)
    assert window.catchup and window.end == start+30000
    with pytest.raises(sqlite3.IntegrityError):
        store.commit(window, FEED, [event(start)]*2)
    assert rec.detail(key)["ticks"]["attempts"] == 0
    rec.finish(key,"STOPPED")
    assert not store.commit(window,FEED,[event(start)])
    assert rec.detail(key)["samples"] == 0


def test_empty_history_and_exhausted_outage(session, client):
    key,start = session
    assert store.commit(store.next_window(key,start+1000),FEED,[])
    for i in range(1,store.MAX_FAILURES+1):
        assert store.commit(store.next_window(key,start+2000),None,[],"SOURCE_UNAVAILABLE") == (i<store.MAX_FAILURES)
    info = rec.detail(key)
    assert info["samples"] == 0 and info["ticks"]["empty_reads"] == 2
    assert info["ticks"]["cursor_ms"] == start+1000 and info["state"] == "FAILED"
    first = client.get(URL+"/"+key+"/windows?limit=1").json()
    assert first["items"][0]["empty_symbols"] == CONFIG.symbols and first["next_cursor"] == 1


def test_recovery_link_and_stop_boundary(client, session, monkeypatch):
    key, start = session
    path = URL+"/"+key
    assert store.commit(store.next_window(key,start+500), FEED,[event(start+200)])
    monkeypatch.setattr(rec,"now_ms",lambda: start+1000)
    rec.finish(key,"STOPPED")
    before = client.get(path+"/download").content
    calls = []
    def history(symbols,a,b,feed):
        calls.append((a,b,feed))
        return FEED,[event(a)]
    monkeypatch.setattr(mt,"read_ticks",history)
    monkeypatch.setattr(store.CaptureClock,"sample",lambda self:(start+1500,0))
    response = client.post(path+"/recover")
    assert response.status_code == 201, response.text
    child = wait_for(client,response.json()["id"],lambda item:item["state"]=="COMPLETE")
    assert calls == [(start+500,start+1000,FEED)]
    assert child["ticks"]["parent_id"] == key and child["samples"] == 1
    assert client.get(path+"/download").content == before
    assert client.post(path+"/recover").status_code == 409
    assert client.get(path).json()["recovered_by"] == child["id"]
    assert client.post(URL+"/"+child["id"]+"/recover").status_code == 409


def test_sampled_sessions_are_unchanged(client):
    key = rec.claim(rec.RecordingConfig(**PARAMS))
    rec.finish(key,"STOPPED")
    path = URL+"/"+key
    assert client.post(path+"/recover").status_code == 404
    assert client.get(path+"/ticks").status_code == 409
    assert client.get(path+"/windows").status_code == 409
    assert "tradeforge.quote-samples.v1" in client.get(path+"/download").text


def test_lease_expiry_recovers_across_windows_and_fences_old_worker(client, session, monkeypatch):
    key, start = session
    path = URL + "/" + key
    assert store.commit(store.next_window(key, start+1000), FEED, [event(start)])
    stale = store.next_window(key, start+2000)
    now = start+61_000
    monkeypatch.setattr(rec, "now_ms", lambda: now)
    monkeypatch.setattr(store, "time_ns", lambda: now*1_000_000)
    monkeypatch.setattr(store.CaptureClock, "sample", lambda self: (now, 0))
    db.initialize()
    assert client.get(path).json()["state"] == "INTERRUPTED"
    before = client.get(path+"/download").content
    calls = []

    def history(symbols, a, b, feed):
        calls.append((a-start, b-start, feed))
        return FEED, [event(stamp) for stamp in range(a, b, 1000)]

    monkeypatch.setattr(mt, "read_ticks", history)
    recovery = client.post(path+"/recover")
    assert recovery.status_code == 201
    child = wait_for(client, recovery.json()["id"], lambda item: item["state"] == "COMPLETE")
    assert calls == [(1000, 31000, FEED), (29000, 60000, FEED)]
    assert child["samples"] == 59 and child["ticks"]["duplicates"] == 2
    assert not store.commit(stale, FEED, [event(start), event(start+1000)])
    assert client.get(path+"/download").content == before

    # A second interpreter opens the same disposable sqlite file with no terminal.
    script = """
import sys
from pathlib import Path
sys.modules["MetaTrader5"] = None
from fastapi import FastAPI
from fastapi.testclient import TestClient
from research_backend.app import db, quote_recording
db.DATABASE = Path(sys.argv[1])
db.initialize()
app = FastAPI()
app.include_router(quote_recording.router)
with TestClient(app) as client:
    response = client.get(sys.argv[2])
    response.raise_for_status()
    sys.stdout.buffer.write(response.content)
"""
    download = URL+"/"+child["id"]+"/download"
    exported = subprocess.check_output(
        [sys.executable, "-c", script, str(db.DATABASE), download], timeout=30,
        env={**os.environ, "TRADEFORGE_DATA_DIR": str(db.DATABASE.parent)})
    assert exported == client.get(download).content


def test_rollback_before_first_clock_sample(session):
    key, start = session
    with pytest.raises(ValueError, match="CLOCK_DISCONTINUITY"):
        store.next_window(key, start-1)


def test_session_limit_rejects_whole_window(session, monkeypatch):
    key, start = session
    monkeypatch.setattr(store, "MAX_SESSION_TICKS", 1)
    ticks = [event(start), event(start, ordinal=1)]
    assert not store.commit(store.next_window(key, start+500), FEED, ticks)
    info = rec.detail(key)
    assert info["reason"] == "TICK_LIMIT" and info["samples"] == 0
    assert info["ticks"]["cursor_ms"] == start
