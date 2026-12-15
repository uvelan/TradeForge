"""Public engine, recovery, archive and schedule tests. No broker dependency."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from unittest.mock import patch

import pytest
from test_recording_candles import BASE, MINUTE, begin
from test_tick_recording import CONFIG, FEED, URL, db, event, rec, store

from research_backend.app import recording_hub as hub

API = "/api/market/engine"
SCHEDULE = API + "/schedule"


def path(key):
    return API + "/sessions/" + key


def frame(client, key, **params):
    result = client.get(path(key) + "/frame", params=params)
    assert result.status_code == 200, result.text
    return result.json()


def test_active_replay_and_late_revisions(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 1)
    assert frame(client, key)["position"] == 0
    assert client.get(path(key) + "/frame?position=0").status_code == 409
    assert client.post(path(key) + "/archive").status_code == 409
    a = event(BASE + 29_700, bid=1.02)
    b = event(BASE + 29_700, ordinal=1, bid=1.09)
    c = event(BASE + 29_900, "GBPUSD", bid=1.04)
    clock[0] += 30_000
    assert store.commit(store.next_window(key, clock[0]), FEED, [a, b, c])
    live = frame(client, key)
    assert live["state"] == "RUNNING" and live["lanes"][0]["slots"][0]["status"] == "PARTIAL"
    clock[0] += 30_000
    delayed = event(BASE + 28_400, bid=1.05)
    assert not store.commit(store.next_window(key, clock[0]), FEED, [delayed, a, b, c, event(BASE + 34_000)])
    saved = frame(client, key)
    assert saved["lanes"][0]["slots"][0]["bid"]["open"] == delayed.bid
    assert saved["lanes"][0]["late_count"] == 1
    for i in (1, 2, 3, 4, 0, 5, 1):
        result = frame(client, key, position=i)
        assert [r["sequence"] for r in result["tape"]] == list(range(i, 0, -1))
        assert sum(l["tick_count"] for l in result["lanes"]) == i
        assert result["lanes"][1]["tick_count"] == int(i >= 3)
        if i:
            bar = result["lanes"][0]["slots"][0]
            assert bar["bid"]["open"] == (1.02 if i < 4 else 1.05)
            assert bar["bid"]["close"] == (1.02 if i == 1 else 1.09 if i < 5 else 1.12)
        else:
            assert result["lanes"][0]["slots"] == []
    assert frame(client, key, position=4)["end_ms"] == BASE + 30_000
    assert client.get(path(key) + "/frame?position=6").status_code == 422
    assert client.get(path(key) + "/frame?position=-1").status_code == 422
    assert client.get(path(key) + "/frame?timeframe=H2").status_code == 422
    assert client.get(path(key) + "/frame?side=last").status_code == 422
    assert client.get(path("absent") + "/frame").status_code == 404
    with db.transaction() as conn:
        conn.execute("DELETE FROM recording_rollups")
        conn.execute("DELETE FROM recording_minutes")
    assert frame(client, key) == saved  # migrated PR 64 database
    assert frame(client, key, position=3)["lanes"][0]["slots"][0]["bid"]["open"] == a.bid


@pytest.mark.parametrize("timeframe", ["M1", "M5", "M15", "M30", "H1", "H4"])
def test_continuous_and_closed_bars(client, monkeypatch, timeframe):
    key, clock = begin(monkeypatch, BASE, 15)
    for i in range(30):
        clock[0] += 30_000
        w = store.next_window(key, clock[0])
        rows = [] if i % 2 else [event(w.cursor, bid=1 + i / 1000)]
        store.commit(w, FEED, rows)
    result = frame(client, key, timeframe=timeframe)
    lane, quiet = result["lanes"]
    assert lane["tick_count"] == 15 and not lane["gaps"]
    assert quiet["gaps"] == [[BASE, BASE + 15 * MINUTE]]
    assert all(s["bid"] is None for s in quiet["slots"])
    assert len(result["events"]) == 9
    assert result["events"][0]["closed_ms"] == BASE + 14 * MINUTE
    assert all(e["state"] == "ABOVE" and e["detected_ms"] >= e["closed_ms"] + 2000 for e in result["events"])
    assert frame(client, key, position=7)["events"] == []
    if timeframe == "M1":
        assert lane["signal"]["state"] == "ABOVE"
        assert frame(client, key, side="ask")["lanes"][0]["signal"]["state"] == "INSIDE"
        assert lane["slots"][-1]["sma10"] == pytest.approx(1.019)
        before = frame(client, key, position=6)["lanes"][0]
        assert before["signal"] is None and before["slots"][-1]["sma5"] is None
    else:
        assert lane["signal"] is None
    if timeframe in ("M1", "M5"):
        old = client.get(
            URL + "/" + key + "/candles", params={"symbol": "EURUSD", "timeframe": timeframe}
        ).json()
        assert old["slots"] == [
            {k: v for k, v in s.items() if k not in ("sma5", "sma10", "closed")} for s in lane["slots"]
        ]


def test_gap_and_outage_do_not_invent_closes(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 8)
    assert store.commit(store.next_window(key, BASE + 1), None, [], "SOURCE_UNAVAILABLE")
    assert frame(client, key)["retries"] == 1
    for i in range(16):
        clock[0] += 30_000
        w = store.next_window(key, clock[0])
        store.commit(w, FEED, [] if i % 2 or i == 12 else [event(w.cursor)])
    report = frame(client, key)
    lane = report["lanes"][0]
    assert report["recovered_windows"] == 1
    assert lane["gaps"] == [[BASE + 6 * MINUTE, BASE + 7 * MINUTE]]
    assert lane["signal"] is None and lane["slots"][-1]["sma5"] is None
    assert not report["coverage_verified"]


def test_rollback_removes_projection(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 1)
    clock[0] += 1000
    with (
        patch.object(store, "publish", side_effect=RuntimeError("write failed")),
        pytest.raises(RuntimeError),
    ):
        store.commit(store.next_window(key, clock[0]), FEED, [event(BASE)])
    for table in ("recording_rollups", "recording_minutes", "recorded_ticks", "tick_windows"):
        assert not db.rows("SELECT * FROM " + table)


def test_archive_identity_retention_and_corruption(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 1)
    clock[0] += 1000
    store.commit(store.next_window(key, clock[0]), FEED, [event(BASE)])
    rec.finish(key, "STOPPED")
    url = path(key) + "/archive"
    original = client.get(URL + "/" + key + "/download").content
    assert client.get(url).status_code == 404
    assert client.post(SCHEDULE, json={"revision": 0, "archive_after_days": 2}).status_code == 200
    hub.archive_due()
    assert client.get(url).status_code == 404
    clock[0] += 2 * hub.DAY
    hub.archive_due()
    db.initialize()
    assert client.get(url).content == original
    assert client.post(url).json()["sha256"] == sha256(original).hexdigest()
    assert client.get(API + "/sessions").json()["items"] == []
    assert client.get(API + "/sessions?archived=true").json()["items"][0]["id"] == key
    assert frame(client, key)["position"] == 1
    assert not db.rows("SELECT * FROM datasets") and not db.rows("SELECT * FROM plan_paper_events")
    hub._path(key).write_bytes(b"tamper")
    assert client.get(url).status_code == 409 and client.post(url).status_code == 409
    assert client.get(URL + "/" + key + "/download").content == original


@pytest.fixture
def manual_schedule(monkeypatch):
    # These tests drive claim_due directly. Install before TestClient starts
    # the lifespan so its poller cannot consume the occurrence under test.
    async def wait_for_shutdown(manager, stop):
        await stop.wait()

    monkeypatch.setattr(hub, "_schedule_loop", wait_for_shutdown)


def test_schedule_is_disabled_and_fenced(manual_schedule, client, monkeypatch):
    monday = int(datetime(2026, 12, 14, 7, tzinfo=UTC).timestamp() * 1000)
    now = [monday - 2 * hub.DAY]
    monkeypatch.setattr(rec, "now_ms", lambda: now[0])
    assert not client.get(SCHEDULE).json()["enabled"] and hub.claim_due() is None
    body = {"enabled": True, "revision": 0, "recording": CONFIG.model_dump()}
    assert client.post(SCHEDULE, json=body | {"utc": "26:99"}).status_code == 422
    assert client.post(SCHEDULE, json=body).status_code == 200
    assert client.post(SCHEDULE, json=body).status_code == 409
    assert hub.claim_due() is None
    now[0] = monday
    with ThreadPoolExecutor(2) as pool:
        jobs = list(filter(None, pool.map(lambda _: hub.claim_due(), range(2))))
    assert len(jobs) == 1
    key, cfg = jobs[0]
    assert cfg == CONFIG and rec.detail(key)["state"] == "RUNNING"
    rec.finish(key, "STOPPED")
    db.initialize()
    assert hub.claim_due() is None
    now[0] += hub.DAY
    busy = rec.claim(CONFIG)
    assert hub.claim_due() is None
    assert client.get(SCHEDULE).json()["last"]["status"] == "BUSY"
    rec.finish(busy, "STOPPED")
    assert hub.claim_due() is None
    now[0] += hub.DAY + 60_000
    assert hub.claim_due() is None
    assert len(db.rows("SELECT * FROM recording_occurrences")) == 2


def test_silence_across_observed_minutes_and_final_millisecond(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 2)
    rows = [
        event(BASE),
        event(BASE + MINUTE - 1),
        event(BASE + MINUTE - 1, ordinal=1, bid=1.03),
        event(BASE + MINUTE + 10),
    ]
    for i in range(4):
        clock[0] += 30000
        w = store.next_window(key, clock[0])
        batch = [t for t in rows if w.start <= t.market_utc_ms < w.end]
        if i in (0, 3):
            batch.append(event(BASE if i == 0 else BASE + 119000, "GBPUSD"))
        store.commit(w, FEED, sorted(batch, key=lambda t: t.market_utc_ms))
    first = frame(client, key, position=3)["lanes"][0]["slots"][0]
    assert first["bid"]["close"] == 1.12 and not first["closed"]
    a, b = frame(client, key)["lanes"]
    assert a["slots"][0]["bid"]["close"] == 1.03 and a["slots"][0]["closed"]
    assert not b["gaps"] and b["silences"] == [[BASE, BASE + 119000]]


def test_scheduler_uses_real_manager_with_controlled_tick_source(manual_schedule, client, monkeypatch):
    from test_quote_recording import wait_for

    from research_backend.app import tick_history

    calls = []

    def source(symbols, left, right, feed):
        calls.append((left, right))
        return FEED, [event(left)]

    monkeypatch.setattr(tick_history, "read_ticks", source)
    # Keep save and both claims in one UTC minute, even at a day boundary.
    # Restore the wall clock before starting the actual recording manager.
    stamp = rec.now_ms()
    due = datetime.fromtimestamp(stamp / 1000, UTC)
    with patch.object(rec, "now_ms", return_value=stamp):
        result = client.post(
            SCHEDULE,
            json={
                "enabled": True,
                "weekdays_only": False,
                "revision": 0,
                "utc": due.strftime("%H:%M"),
                "recording": CONFIG.model_dump(),
            },
        )
        assert result.status_code == 200
        job = hub.claim_due()
        assert job
        assert hub.claim_due() is None
    assert len(db.rows("SELECT * FROM recording_occurrences")) == 1
    key = client.portal.call(client.app.state.quote_recorder.launch, *job)
    wait_for(client, key, lambda item: item["samples"] >= 1)
    client.post(URL + "/" + key + "/stop")
    assert calls and frame(client, key)["state"] == "STOPPED"
    assert client.get(SCHEDULE).json()["last"]["recording_id"] == key


def test_archive_refuses_incomplete_source_and_interrupted_publication(client, monkeypatch):
    key, clock = begin(monkeypatch, BASE, 1)
    clock[0] += 1000
    store.commit(store.next_window(key, clock[0]), FEED, [event(BASE)])
    rec.finish(key, "STOPPED")
    with db.transaction() as conn:
        conn.execute("UPDATE quote_recordings SET samples=2 WHERE id=?", (key,))
    assert client.post(path(key) + "/archive").status_code == 409
    assert not hub._path(key).exists()
    with db.transaction() as conn:
        conn.execute("UPDATE quote_recordings SET samples=1 WHERE id=?", (key,))
    with patch.object(hub.os, "link", side_effect=OSError("disk error")):
        assert client.post(path(key) + "/archive").status_code == 503
    assert not list(hub._path(key).parent.iterdir())
    original = client.get(URL + "/" + key + "/download").content
    hub._path(key).write_bytes(original)
    assert client.post(path(key) + "/archive").json()["sha256"] == sha256(original).hexdigest()


def test_unrelated_sample_and_history_pagination(client):
    sample = rec.claim(rec.RecordingConfig(symbols=["EURUSD"]))
    rec.finish(sample, "STOPPED")
    assert client.get(path(sample) + "/frame").status_code == 409
    assert client.post(path(sample) + "/archive").status_code == 409
    keys = []
    for _ in range(32):
        keys.append(rec.claim(CONFIG))
        rec.finish(keys[-1], "STOPPED")
    a = client.get(API + "/sessions").json()
    b = client.get(API + "/sessions", params={"before": a["next_cursor"]}).json()
    assert b["next_cursor"] is None
    assert [r["id"] for r in a["items"] + b["items"]] == keys[::-1]
