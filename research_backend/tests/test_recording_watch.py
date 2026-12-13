"""Synthetic market time, real SQLite transactions and public alert endpoints."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3
import time

import pytest
from test_recording_candles import BASE, MINUTE, begin
from test_tick_recording import FEED, URL, db, event, rec, store

from research_backend.app import recording_watch as watch

ROOT = "/api/market/engine/watch"
RULE = dict(name="London cross", kind="LEVEL_CROSS", level=1.05)


def save(client, *rules, enabled=True, revision=0):
    return client.post(ROOT + "/settings", json=dict(enabled=enabled, revision=revision, rules=rules))


def record(monkeypatch, prices, late=False):
    key, clock = begin(monkeypatch, BASE, len(prices))
    for i, price in enumerate(prices):
        for half in (0, 1):
            clock[0] += 30000
            window = store.next_window(key, clock[0])
            rows = [] if half or price is None else [event(window.cursor, bid=price)]
            if late and i == 2 and not half:
                rows.insert(0, event(window.cursor - 1, bid=1.08))
            store.commit(window, FEED, rows)
    return key


def inbox(client, **params):
    response = client.get(ROOT + "/inbox", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def finish(key):
    run = db.one("SELECT id FROM recording_watch_runs WHERE recording_id=?", (key,))
    watch.advance(run["id"])
    return run["id"]


@pytest.mark.parametrize("rule", [
    {**RULE, "level": 0}, {**RULE, "level": "1.02"}, {**RULE, "frame": "H4"},
    {**RULE, "name": " "}, {**RULE, "direction": "BUY"}, {**RULE, "symbol": "../symbol"},
    {**RULE, "lookback": 5}, {**RULE, "extra": True},
    dict(name="long", kind="BREAKOUT", lookback=50, frame="M30"),
    dict(name="empty", kind="BREAKOUT"), dict(name="invalid", kind="SMA_CROSS", frame="H1"),
])
def test_invalid_rule(rule):
    with pytest.raises(ValueError):
        watch.Rule.model_validate(rule)


def test_version_and_scope(client, monkeypatch):
    assert client.get(ROOT + "/settings").json() == dict(enabled=False, revision=0, rules=[])
    first = record(monkeypatch, [1.01])
    assert save(client).status_code == 422
    assert save(client, RULE, dict(RULE, name="Other")).status_code == 422
    assert save(client, RULE, dict(RULE, name="london CROSS", level=2)).status_code == 422
    assert save(client, RULE).json()["revision"] == 1
    assert save(client, RULE).status_code == 409
    assert save(client, RULE, revision=1).json()["revision"] == 1
    key, clock = begin(monkeypatch, BASE, 1)
    assert client.post(ROOT + "/scan/" + key, json={"revision": 1}).status_code == 409
    assert save(client, RULE, revision=1, enabled=False).json()["revision"] == 2
    rec.finish(key, "STOPPED")
    third = record(monkeypatch, [1.01])
    assert not inbox(client, recording=first)["runs"] and not inbox(client, recording=third)["runs"]
    assert inbox(client, recording=key)["runs"][0]["revision"] == 1
    assert client.post(ROOT + "/scan/" + key, json={"revision": 1}).status_code == 409


def test_sealed_close_and_pinned_replay(client, monkeypatch):
    assert save(client, RULE).is_success
    key = record(monkeypatch, [1.01, 1.04, None, 1.09], late=True)
    url = URL + "/" + key + "/download"
    original = client.get(url).content
    finish(key)
    alert, = inbox(client)["items"]
    assert (alert["direction"], alert["position"], alert["attempt"]) == ("UP", 3, 5)
    assert alert["closed_ms"] == BASE + 2 * MINUTE
    assert alert["end_ms"] == BASE + 150000
    assert alert["evidence"]["close"] == 1.08
    frame = f"/api/market/engine/sessions/{key}/frame?alert_id={alert['id']}"
    pin = client.get(frame).json()
    assert pin["state"] == "SNAPSHOT" and pin["end_ms"] == alert["end_ms"]
    assert pin["position"] == pin["total"] == 3 and pin["tape"][0]["late"]
    assert client.get(frame + "&position=4").status_code == 422
    rewind = client.get(frame + "&position=2").json()
    assert rewind["lanes"][0]["slots"][1]["bid"]["close"] == 1.04
    assert client.get(frame + "&position=0").json()["tape"] == []
    assert not client.get(frame + "&position=0").json()["events"]
    other = record(monkeypatch, [1.06])
    assert client.get(frame.replace(key, other)).status_code == 404
    assert client.get(url).content == original
    assert db.one("SELECT COUNT(*) AS n FROM plan_paper_events")["n"] == 0


def test_empty_confirmation_window_and_background_worker(client, monkeypatch):
    assert save(client, RULE).is_success
    key = record(monkeypatch, [1.01, 1.08, None, None, None])
    for _ in range(60):
        if inbox(client)["items"]:
            break
        time.sleep(.05)
    alert, = inbox(client)["items"]
    assert alert["origin"] == "CAPTURE"
    assert (alert["position"], alert["attempt"]) == (2, 5)
    frame = f"/api/market/engine/sessions/{key}/frame"
    assert client.get(frame).json()["end_ms"] == BASE + 5 * MINUTE
    assert client.get(frame, params={"alert_id": alert["id"]}).json()["end_ms"] == BASE + 150000


def test_concurrent_scan_review_and_restart(client, monkeypatch):
    key = record(monkeypatch, [1.07, 1.02, 1.08, 1.01])
    assert save(client, RULE, enabled=False).is_success
    def start(_):
        return client.post(ROOT + "/scan/" + key, json={"revision": 1}).json()["id"]
    with ThreadPoolExecutor(3) as pool:
        ids = list(pool.map(start, range(3)))
        assert len(set(ids)) == 1
        list(pool.map(watch.advance, ids))
    alerts = inbox(client, origin="SCAN", symbol="EURUSD")["items"]
    assert [a["direction"] for a in alerts] == ["UP", "DOWN"]
    assert not inbox(client, origin="CAPTURE")["items"]
    item = ROOT + "/alerts/" + str(alerts[0]["id"])
    payload = dict(status="REVIEWED", note="Controlled replay", revision=0)
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _: client.post(item + "/review", json=payload).status_code, range(2)))
    assert sorted(codes) == [200, 409]
    assert len(inbox(client, status="NEW")["items"]) == 1
    assert client.post(item + "/review", json=dict(payload, revision=1, status="NEW")).is_success
    before = client.get(item).json()
    assert len(before["reviews"]) == 2
    db.initialize()
    assert client.get(item).json() == before
    assert start(0) == ids[0]
    assert len(inbox(client)["items"]) == 2
    for table in ("recording_alerts", "recording_watches", "recording_alert_reviews"):
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute("DELETE FROM " + table)


def test_rule_types_ties_gaps_and_final_unsealed_minute(client, monkeypatch):
    rules = [dict(name="B", kind="BREAKOUT", lookback=2), dict(name="F", kind="FVG"),
             dict(name="S", kind="SMA_CROSS"), dict(RULE, name="ask", side="ask"),
             dict(RULE, name="down", direction="DOWN")]
    assert save(client, *rules).is_success
    key = record(monkeypatch, [1.02] * 10 + [1.08, 1.08, None, 1.02, 1.02, 1.09])
    finish(key)
    hits = inbox(client)["items"]
    assert sorted(a["rule"]["name"] for a in hits) == ["B", "F", "F", "S"]
    assert all(a["direction"] == "UP" and a["symbol"] == "EURUSD" for a in hits)
    assert all(a["closed_ms"] <= BASE + 12 * MINUTE for a in hits)


def test_pagination_and_durable_checkpoints(client, monkeypatch):
    monkeypatch.setattr(watch, "pending", lambda: None)
    assert save(client, RULE).is_success
    key = record(monkeypatch, [1.01, 1.08] * 18)
    run = finish(key)
    assert inbox(client)["runs"][0]["state"] == "PENDING"
    watch.mark_failed(run, BASE)
    assert inbox(client)["runs"][0]["state"] == "PENDING"
    watch.mark_failed(run, BASE + 30 * MINUTE)
    assert client.post(f"{ROOT}/runs/{run}/retry").is_success
    assert client.post(f"{ROOT}/runs/{run}/retry").status_code == 409
    finish(key)
    one = inbox(client)
    two = inbox(client, before=one["next_cursor"])
    rows = one["items"] + two["items"]
    assert len(one["items"]) == 25 and len({a["id"] for a in rows}) == len(rows) == 34
    assert two["next_cursor"] is None and one["runs"][0]["state"] == "COMPLETE"


def test_active_banner_matches_scan_and_respects_config_changes(client, monkeypatch):
    assert save(client, RULE).is_success
    key, clock = begin(monkeypatch, BASE, 5)
    for i in range(5):
        clock[0] += 30000
        w = store.next_window(key, clock[0])
        rows = [event(w.cursor, bid=1.01 + .03 * i)] if i in (0, 2) else []
        assert store.commit(w, FEED, rows)
        if i == 3:
            finish(key)
            assert not inbox(client)["items"]  # the close has not passed reconciliation
    finish(key)
    url = f"/api/market/engine/sessions/{key}/frame"
    banner = client.get(url).json()["watch"]
    assert banner["rule_name"] == RULE["name"] and banner["evaluated"] == banner["skipped"] == 1
    assert banner["direction"] == "UP"
    alert, = inbox(client)["items"]
    assert "watch" not in client.get(url, params={"alert_id": alert["id"]}).json()
    assert save(client, RULE, revision=1, enabled=False).is_success
    rec.finish(key, "STOPPED")
    assert client.post(ROOT + "/scan/" + key, json={"revision": 2}).is_success
    for run in inbox(client)["runs"]:
        watch.advance(run["id"])
    historical, = inbox(client, origin="SCAN")["items"]
    for field in ("symbol", "direction", "evidence", "closed_ms", "position", "attempt", "end_ms"):
        assert historical[field] == alert[field]


def test_partial_first_bucket_and_exact_timeframe(client, monkeypatch):
    rule = dict(RULE, frame="M5", symbol="EURUSD")
    assert save(client, rule).is_success
    key, clock = begin(monkeypatch, BASE + 1000, 16)
    for i in range(32):
        clock[0] += 30000
        w = store.next_window(key, clock[0])
        bid = 1.01 if i < 10 or i >= 20 else 1.09
        store.commit(w, FEED, [event(w.cursor, bid=bid)] if i % 2 == 0 else [])
    finish(key)
    item, = inbox(client)["items"]
    assert item["closed_ms"] == BASE + 15 * MINUTE and item["direction"] == "DOWN"
    run, = inbox(client)["runs"]
    assert run["skipped"] == run["evaluated"] == 1


def test_relaunch_continues_checkpoint_once(client, tmp_path, monkeypatch):
    import json
    import os
    import subprocess
    import sys

    monkeypatch.setattr(watch, "pending", lambda: None)
    assert save(client, RULE).is_success
    key = record(monkeypatch, [1.01, 1.08] * 18)
    run_id = finish(key)
    first = inbox(client)["items"][0]
    assert client.post(ROOT + f"/alerts/{first['id']}/review",
                       json=dict(revision=0, note="Before restart", status="REVIEWED")).is_success
    isolated = tmp_path / "relaunch"
    isolated.mkdir()
    with db.transaction() as source:
        target = sqlite3.connect(isolated / "tradeforge.sqlite3")
        try:
            source.backup(target)
        finally:
            target.close()
    program = """
import sys, json
sys.modules["MetaTrader5"] = None
from research_backend.app import db, recording_watch
db.initialize()
recording_watch.advance(int(sys.argv[1]))
print(json.dumps([db.rows("SELECT * FROM recording_alerts ORDER BY id"),
                  db.rows("SELECT * FROM recording_alert_reviews"),
                  db.one("SELECT * FROM recording_watch_runs")], sort_keys=True))
"""
    def reopen():
        return json.loads(subprocess.check_output(
            [sys.executable, "-c", program, str(run_id)], timeout=30,
            env=dict(os.environ, TRADEFORGE_STORAGE=str(tmp_path), TRADEFORGE_DATA_DIR=str(isolated))))
    alerts, reviews, run = reopened = reopen()
    assert reopened == reopen()
    assert run["state"] == "COMPLETE" and run["last_position"] == 36
    assert reviews[0]["note"] == "Before restart"
    assert [item["position"] for item in alerts] == list(range(3, 37))


def test_failed_publication_rolls_back_alerts_and_progress(client, monkeypatch):
    monkeypatch.setattr(watch, "pending", lambda: None)
    assert save(client, RULE).is_success
    key = record(monkeypatch, [1.01, 1.07, 1.02, 1.09])
    run = inbox(client, recording=key)["runs"][0]
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER block_second BEFORE INSERT ON recording_alerts
            WHEN NEW.direction='DOWN' BEGIN SELECT RAISE(ABORT,'controlled failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        watch.advance(run["id"])
    assert inbox(client)["items"] == []
    assert inbox(client)["runs"][0] == run
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER block_second")
    finish(key)
    assert len(inbox(client)["items"]) == 2


def test_historical_legacy_and_archived_recordings(client, monkeypatch):
    key = record(monkeypatch, [1.01, 1.08, 1.02, 1.04])
    endpoint = "/api/market/engine/sessions/" + key
    assert client.post(endpoint + "/archive").is_success
    archive = client.get(endpoint + "/archive").content
    with db.transaction() as conn:
        conn.execute("DELETE FROM recording_rollups")
        conn.execute("DELETE FROM recording_minutes")
    assert save(client, RULE, enabled=False).is_success
    assert client.post(ROOT + "/scan/" + key, json={"revision": 1}).is_success
    finish(key)
    alerts = inbox(client)["items"]
    assert [item["direction"] for item in alerts] == ["DOWN", "UP"]
    assert client.get(endpoint + "/archive").content == archive
    assert client.get(endpoint + "/frame", params={"alert_id": alerts[1]["id"]}).json()["total"] == 3


def test_inbox_scopes_results_and_progress_to_one_run(client, monkeypatch):
    monkeypatch.setattr(watch, "pending", lambda: None)
    key = record(monkeypatch, [1.01, 1.08, 1.02, 1.09])
    other = record(monkeypatch, [1.01])
    ids = []
    for v, level in enumerate((1.05, 1.5), 1):
        assert save(client, dict(RULE, level=level), enabled=False, revision=v - 1).is_success
        run = client.post(ROOT + "/scan/" + key, json={"revision": v}).json()
        ids.append(run["id"])
        watch.advance(run["id"])
    empty = inbox(client, recording=key, run_id=ids[1])
    assert [run["id"] for run in empty["runs"]] == [ids[1]]
    assert empty["items"] == [] and empty["next_cursor"] is None
    first = inbox(client, run_id=ids[0], symbol="EURUSD", status="NEW")
    assert len(first["items"]) == 2 and first["runs"][0]["matches"] == 2
    assert [a["direction"] for a in inbox(client, run_id=ids[0], before=first["items"][0]["id"])["items"]] == ["UP"]
    assert inbox(client, recording=other, run_id=ids[0]) == dict(items=[], next_cursor=None, runs=[])
    assert len(inbox(client, recording=key)["runs"]) == 2
    assert client.get(ROOT + "/inbox?run_id=0").status_code == 422
