"""Read-only recorder tests. All terminal and clock data are controlled."""
import json
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from research_backend.app import db, quote_recording as rec, recording_source as source

URL = "/api/market/recordings"
PARAMS = dict(symbols=["EURUSD", "GBPUSD"], minutes=1, interval_seconds=1)
NOW = 1_796_810_400_123


def terminal(monkeypatch, server="MetaQuotes-Demo", bid=1.08, ask=1.0802, offset=7200):
    terminal = SimpleNamespace(
        initialize=lambda timeout: True,
        account_info=lambda: SimpleNamespace(server=server, login=123),
        symbol_select=lambda symbol, select: symbol != "MISSING",
        symbol_info_tick=lambda symbol: SimpleNamespace(bid=bid, ask=ask, time_msc=NOW+offset*1000))
    # Explicit local adapters keep this fixture's injected Python objects in process.
    from research_backend.app import tick_history
    quotes, ticks = source.read_quotes, tick_history.read_ticks
    monkeypatch.setattr(source, "read_quotes", lambda *args: quotes(*args))
    monkeypatch.setattr(tick_history, "read_ticks", lambda *args: ticks(*args))
    monkeypatch.setitem(sys.modules, "MetaTrader5", terminal)
    monkeypatch.setattr(source, "time_ns", lambda: NOW * 1_000_000)
    return terminal


def wait_for(client, key, predicate):
    end = monotonic()+6
    while monotonic() < end:
        detail = client.get(URL+"/"+key).json()
        if predicate(detail):
            return detail
        sleep(.03)
    pytest.fail(f"Recorder did not reach expected state {detail}")


def test_sample_stop_resume_history_and_export(client, monkeypatch):
    terminal(monkeypatch)
    result = client.post(URL, json=PARAMS)
    assert result.status_code == 201
    key = result.json()["id"]
    path = URL+"/"+key
    live = wait_for(client, key, lambda r: r["samples"]>=4)
    assert live["state"] == "RUNNING" and live["feed_id"].startswith("mt5-")
    assert [s["symbol"] for s in live["latest"]] == PARAMS["symbols"]
    assert client.get(path+"/download").status_code == 409
    assert client.post(URL, json=PARAMS).status_code == 409
    done = client.post(path+"/stop", json={}).json()
    assert done["state"] == "STOPPED"
    assert client.post(path+"/stop", json={}).json() == done
    db.initialize()
    assert client.get(path).json() == done
    assert client.get(URL).json()["items"][0]["samples"] == done["samples"]
    page = client.get(path+"/samples?limit=2").json()
    assert page["next_cursor"] == 2
    rest = client.get(path+"/samples?after=2").json()
    assert rest["next_cursor"] is None
    samples = page["items"] + rest["items"]
    assert [s["sequence"] for s in samples] == list(range(1,done["samples"]+1))
    for sample in samples:
        assert sample["received_utc_ms"] == sample["market_utc_ms"] == NOW
        assert sample["broker_ms"] == NOW+7_200_000
        assert sample["quality"] == "CURRENT"
        assert (sample["bid"], sample["ask"]) == (1.08, 1.0802)
    download = client.get(path+"/download")
    header, *rows = map(json.loads, download.text.splitlines())
    assert header["recording"]["id"] == key and rows == samples
    assert "MetaQuotes-Demo" not in download.text and "login" not in download.text
    assert not db.rows("SELECT * FROM datasets")
    assert not db.rows("SELECT * FROM plan_paper_events")
    for sql in ["DELETE FROM quote_samples", "UPDATE quote_samples SET bid=1"]:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"), db.transaction() as conn:
            conn.execute(sql)


@pytest.mark.parametrize("extra", [dict(symbols=[]), dict(symbols=["EURUSD","eurusd"]),
                                   dict(symbols=["A/B"]),dict(interval_seconds=True),dict(interval_seconds=0),
                                   dict(minutes=481),dict(minutes=0),dict(execute=True)])
def test_bad_config(client, extra):
    assert client.post(URL, json=PARAMS | extra).status_code == 422
    assert client.get(URL).json()["items"] == []


def test_no_bridge_and_no_synthetic_fallback(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    key = client.post(URL, json=PARAMS).json()["id"]
    done = wait_for(client, key, lambda r: r["state"]=="FAILED")
    assert done["reason"] == "NO_QUOTES"
    assert done["unavailable"] == done["samples"] == 6
    assert all(s["bid"] is None and s["ask"] is None for s in done["latest"])


def test_stop_fences_late_poll_and_other_tab(client, monkeypatch):
    started, release = threading.Event(), threading.Event()
    def blocked(symbols):
        started.set()
        release.wait(5)
        return None, [source.unavailable(s) for s in symbols]
    monkeypatch.setattr(source, "read_quotes", blocked)
    key = client.post(URL, json=PARAMS).json()["id"]
    try:
        assert started.wait(2)
        assert client.post(URL+"/"+key+"/stop").json()["samples"] == 0
        other = client.post(URL, json=PARAMS).json()["id"]
        assert client.post(URL+"/"+key+"/stop").json()["state"] == "STOPPED"
        assert client.get(URL+"/"+other).json()["state"] == "RUNNING"
        assert not rec.append_batch(key, None, [], 0, False)
    finally:
        release.set()
    assert client.get(URL+"/"+key+"/samples").json()["items"] == []


def test_owner_lease_expiry_and_replacement(client, monkeypatch):
    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    config = rec.RecordingConfig(**PARAMS)
    def claim_once(_):
        try:
            return rec.claim(config)
        except rec.HTTPException as e:
            assert e.status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        owners = list(filter(None, pool.map(claim_once, range(2))))
    assert len(owners) == 1
    monkeypatch.setattr(rec, "now_ms", lambda: NOW+rec.LEASE_MS)
    assert rec.detail(owners[0])["state"] == "INTERRUPTED"
    new = rec.claim(config)
    assert not rec.append_batch(owners[0], None, [], 0, False)
    assert rec.detail(new)["state"] == "RUNNING"


def test_session_boundaries_and_feed_change(client, monkeypatch):
    terminal(monkeypatch)
    monkeypatch.setattr(rec, "now_ms", lambda: NOW)
    cfg = rec.RecordingConfig(**PARAMS)
    key = rec.claim(cfg)
    feed, batch = source.read_quotes(cfg.symbols)
    assert rec.append_batch(key, feed, batch, 2, False)
    assert not rec.append_batch(key, "second-feed", batch, 0, False)
    result = rec.detail(key)
    assert result["reason"] == "FEED_CHANGED" and result["samples"] == 2 and result["missed_polls"] == 2
    key = rec.claim(cfg)
    for seconds in [20,40,59]:
        monkeypatch.setattr(rec, "now_ms", lambda: NOW+seconds*1000)
        assert rec.append_batch(key, feed, batch, 0, False)
    monkeypatch.setattr(rec, "now_ms", lambda: NOW+60000)
    assert not rec.append_batch(key, feed, batch, 0, False)
    assert rec.detail(key)["state"] == "COMPLETE" and rec.detail(key)["samples"] == 6


def test_clock_quality_and_bad_quotes(monkeypatch):
    terminal(monkeypatch, server="Other")
    _, (unknown, missing) = source.read_quotes(["EURUSD","MISSING"])
    assert unknown["quality"] == "CLOCK_UNKNOWN" and unknown["market_utc_ms"] is None
    assert missing["quality"] == "UNAVAILABLE" and missing["bid"] is None
    terminal(monkeypatch, offset=7140)
    assert source.read_quotes(["EURUSD"])[1][0]["quality"] == "STALE"
    for price in (0, 1.2, float("nan"), True, "1.08"):
        terminal(monkeypatch, bid=price)
        assert source.read_quotes(["EURUSD"])[1][0]["quality"] == "UNAVAILABLE"
    mt5 = terminal(monkeypatch)
    servers = iter(["A","B"])
    mt5.account_info = lambda: SimpleNamespace(server=next(servers))
    with pytest.raises(source.FeedChanged):
        source.read_quotes(["EURUSD"])


def test_history_cursor_and_unknown_session(client):
    cfg = rec.RecordingConfig(**PARAMS)
    keys = []
    for _ in range(22):
        keys.append(rec.claim(cfg))
        rec.finish(keys[-1], "STOPPED")
    page = client.get(URL).json()
    more = client.get(URL+"?before="+str(page["next_cursor"])).json()
    assert [r["id"] for r in page["items"]+more["items"]] == keys[::-1]
    assert more["next_cursor"] is None
    assert client.get(URL+"/absent").status_code == 404
    assert client.get(URL+"/"+keys[0]+"/samples?limit=1001").status_code == 422


@pytest.mark.parametrize("exception,reason", [(TimeoutError(), "SOURCE_TIMEOUT"),
                                               (source.FeedChanged(), "FEED_CHANGED")])
def test_source_failure_stops_without_mixed_rows(client, monkeypatch, exception, reason):
    def fail(symbols):
        raise exception
    monkeypatch.setattr(source, "read_quotes", fail)
    key = client.post(URL, json=PARAMS).json()["id"]
    done = wait_for(client, key, lambda r: r["state"] == "FAILED")
    assert done["reason"] == reason and done["samples"] == 0


def test_atomic_batch_and_partial_outage(client, monkeypatch):
    terminal(monkeypatch)
    cfg = rec.RecordingConfig(symbols=["EURUSD", "MISSING"])
    key = rec.claim(cfg)
    feed, batch = source.read_quotes(cfg.symbols)
    broken = [batch[0], batch[1] | dict(bid=1.)]
    with pytest.raises(sqlite3.IntegrityError):
        rec.append_batch(key, feed, broken, 0, False)
    assert rec.detail(key)["latest"] == []
    assert rec.append_batch(key, feed, batch, 0, False)
    info = rec.detail(key)
    assert info["samples"] == 2 and info["unavailable"] == 1
    assert [row["quality"] for row in info["latest"]] == ["CURRENT", "UNAVAILABLE"]


def test_api_shutdown_marks_recording_interrupted(client, monkeypatch):
    terminal(monkeypatch)
    key = client.post(URL, json=PARAMS).json()["id"]
    wait_for(client, key, lambda r: r["samples"]>0)
    client.portal.call(client.app.state.quote_recorder.shutdown)
    done = rec.detail(key)
    assert done["state"] == "INTERRUPTED" and done["reason"] == "SHUTDOWN"
    assert done["samples"] >= 2
