"""Concurrent publication and lease tests using the real WAL database."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Barrier

import pytest

from test_tick_recording import CONFIG, FEED, NOW, URL, db, event, rec, store
from test_quote_recording import PARAMS, source


@pytest.mark.parametrize("ticks", [True, False])
def test_expiry_during_publication(client, monkeypatch, ticks):
    clock = [NOW]
    monkeypatch.setattr(rec, "now_ms", lambda: clock[0])
    monkeypatch.setattr(store, "time_ns", lambda: clock[0]*1_000_000)
    key = rec.claim(CONFIG if ticks else rec.RecordingConfig(**PARAMS))
    path = URL+"/"+key

    def publish(n):
        if ticks:
            w = store.next_window(key, NOW+n*1000)
            return store.commit(w, FEED, [event(NOW+i*1000) for i in range(n)])
        return rec.append_batch(key, None, [source.unavailable(s) for s in CONFIG.symbols], 0, False)

    assert publish(1)
    initial = rec.detail(key)
    paused, release, reading = Event(), Event(), Event()
    original = db.connect

    def connect():
        conn = original()

        def trace(sql):
            if sql.startswith("INSERT INTO "+("recorded_ticks" if ticks else "quote_samples")):
                paused.set()
                release.wait(8)
            if paused.is_set() and "SELECT" in sql and "quote_recordings" in sql:
                reading.set()
        conn.set_trace_callback(trace)
        return conn

    monkeypatch.setattr(db, "connect", connect)
    clock[0] = NOW+rec.LEASE_MS-1
    with ThreadPoolExecutor(2) as pool:
        writer = pool.submit(publish, 2)
        try:
            assert paused.wait(5)
            clock[0] += 2
            download = pool.submit(client.get, path+"/download")
            assert reading.wait(5)
        finally:
            release.set()
        first = download.result(8)
        published = writer.result(8)
    stored = db.one("SELECT * FROM quote_recordings WHERE id=?", (key,))
    print("concurrent download", first.status_code, "published", published, "persisted", stored["state"], stored["samples"])
    assert not published and stored["state"] == "INTERRUPTED"
    assert stored["samples"] == initial["samples"]
    assert first.status_code in (200, 503)
    original_export = client.get(path+"/download")
    assert original_export.status_code == 200
    if first.status_code == 200:
        assert first.content == original_export.content
    assert rec.detail(key)["reason"] == "LEASE_EXPIRED"
    assert client.get(URL).json()["items"][0]["state"] == "INTERRUPTED"
    db.initialize()
    if ticks:
        assert rec.detail(key)["ticks"] == initial["ticks"]
        assert len(client.get(path+"/windows").json()["items"]) == 1
        child = rec.claim(None, key)
        assert rec.detail(child)["ticks"]["from_ms"] == NOW+1000
        rec.finish(child, "STOPPED")
    other = rec.claim(CONFIG)
    assert not rec.append_batch(key, None, [], 0, False)
    assert rec.detail(other)["samples"] == 0
    assert client.get(path+"/download").content == original_export.content


def test_expiry_on_read_is_durable(client, monkeypatch):
    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    key = rec.claim(CONFIG)
    monkeypatch.setattr(rec, "now_ms", lambda: NOW+rec.LEASE_MS)
    first = client.get(URL+"/"+key+"/download")
    assert first.status_code == 200
    assert db.one("SELECT state FROM quote_recordings WHERE id=?", (key,))["state"] == "INTERRUPTED"
    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    assert client.get(URL+"/"+key+"/download").content == first.content


def test_healthy_status_does_not_require_writer(client):
    key = rec.claim(CONFIG)
    with db.transaction() as lock:
        lock.execute("BEGIN IMMEDIATE")
        assert rec.detail(key)["state"]=="RUNNING"
        assert client.get(URL).json()["items"][0]["state"]=="RUNNING"
        assert client.get(URL+"/"+key+"/download").status_code==409


def test_expired_locked_reader_cannot_export(client, monkeypatch):
    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    key = rec.claim(CONFIG)
    monkeypatch.setattr(rec, "now_ms", lambda: NOW+rec.LEASE_MS)
    with db.transaction() as lock:
        lock.execute("BEGIN IMMEDIATE")
        assert client.get(URL+"/"+key+"/download").status_code == 503
    assert client.get(URL).json()["items"][0]["state"]=="INTERRUPTED"
    assert db.one("SELECT state FROM quote_recordings")["state"]=="INTERRUPTED"


def test_stop_append_and_competing_recovery(client):
    key = rec.claim(CONFIG)
    start = rec.detail(key)["started_ms"]
    assert store.commit(store.next_window(key,start+1), FEED, [event(start)])
    w = store.next_window(key,start+2)
    gate = Barrier(2)

    def append():
        gate.wait()
        return store.commit(w, FEED, [event(start),event(start+1)])

    with ThreadPoolExecutor(2) as pool:
        writer = pool.submit(append)
        gate.wait()
        rec.finish(key,"STOPPED")
        saved = client.get(URL+"/"+key+"/download")
        assert saved.status_code==200
        assert rec.detail(key)["samples"]==1+int(writer.result())
        assert client.get(URL+"/"+key+"/download").content==saved.content
        assert not store.commit(w, FEED, [])
        gate = Barrier(2)

        def claim(parent):
            gate.wait()
            try:
                return rec.claim(CONFIG, parent)
            except rec.HTTPException as exc:
                assert exc.status_code == 409

        owners = list(filter(None, pool.map(claim,[key,None])))
        assert len(owners)==1 and rec.detail(owners[0])["state"]=="RUNNING"
        assert client.get(URL+"/"+key+"/download").content==saved.content


def test_disk_failure_and_cancel_roll_back_every_table(client):
    import sqlite3

    key = rec.claim(CONFIG)
    initial = rec.detail(key)
    w = store.next_window(key,initial["started_ms"]+1000)
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER disk_failure BEFORE UPDATE ON quote_recordings
                        BEGIN SELECT RAISE(ABORT,'disk failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="disk failure"):
        store.commit(w, FEED, [event(w.start)])
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER disk_failure")
    cancelled = Event()
    cancelled.set()
    assert not store.commit(w, FEED, [event(w.start)], cancelled=cancelled)
    assert rec.detail(key)==initial
    for table in ("tick_windows","tick_window_audit","recorded_ticks"):
        assert not db.rows("SELECT * FROM "+table)


def test_concurrent_downloads_and_restart_after_expiry(client, monkeypatch):
    import os
    import subprocess
    import sys

    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    key = rec.claim(CONFIG)
    path = URL+"/"+key+"/download"
    script = """
import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from research_backend.app import db, quote_recording as rec
db.DATABASE = Path(sys.argv[1])
rec.now_ms=lambda: int(sys.argv[3])
db.initialize()
app=FastAPI()
app.include_router(rec.router)
with TestClient(app) as api:
    response=api.get(sys.argv[2])
    response.raise_for_status()
    sys.stdout.buffer.write(response.content)
"""
    body = subprocess.check_output([sys.executable,"-c",script,str(db.DATABASE),path,str(NOW+rec.LEASE_MS)],
              env={**os.environ,"TRADEFORGE_DATA_DIR":str(db.DATABASE.parent)},timeout=30)
    assert rec.detail(key)["state"]=="INTERRUPTED"
    with ThreadPoolExecutor(4) as pool:
        assert all(r.status_code==200 and r.content==body for r in pool.map(client.get,[path]*4))
