from concurrent.futures import ThreadPoolExecutor

import pytest

from research_backend.app import (
    db,
    forward_routes,
    forward_store,
    operations,
    ops_policy,
    tick_capture,
)
from research_backend.app import quote_recording as rec
from research_backend.app import recording_hub as hub
from research_backend.tests.test_forward import ROOT, Tape, post

OPS = "/api/operations"
DEFAULT = {"revision": 0, "recovery": False, "backup_utc": None, "template": None}


@pytest.fixture
def tape(monkeypatch):
    async def asleep(manager, stop):
        await stop.wait()

    t = Tape()
    monkeypatch.setattr(operations, "supervise", asleep)
    monkeypatch.setattr(hub, "supervise", asleep)
    monkeypatch.setattr(forward_routes, "process", lambda mode: False)
    monkeypatch.setattr(rec, "now_ms", lambda: t.now)
    monkeypatch.setattr(forward_store, "now", lambda: t.now)
    monkeypatch.setattr(tick_capture, "time_ns", lambda: t.now * 1_000_000)
    return t


def enable(client, **changes):
    return post(client, OPS + "/settings", DEFAULT | {"recovery": True} | changes)


def test_policy_default_and_revision(tape, client):
    assert client.get(OPS + "/settings").json()["recovery"] is False
    tape.start()
    assert enable(client)["revision"] == 1
    assert client.post(OPS + "/settings", json=DEFAULT).status_code == 409
    assert (
        client.post(
            OPS + "/settings", json=DEFAULT | {"backup_utc": "24:00"}
        ).status_code
        == 422
    )
    assert (
        client.post(OPS + "/settings", json=DEFAULT | {"recovery": "true"}).status_code
        == 422
    )
    assert (
        client.post(
            OPS + "/settings",
            json=DEFAULT | {"revision": 1, "template": "FW-" + "1" * 32},
        ).status_code
        == 404
    )
    rec.finish(tape.key, "FAILED", "SOURCE_TIMEOUT")
    tape.now += 20000
    assert not ops_policy.claim_recovery()
    assert not db.rows("SELECT * FROM ops_captures")


def test_tick_health_clock_and_integrity(tape, client):
    assert client.get(OPS + "/health").json()["recording"] is None
    tape.start(("EURUSD", "GBPUSD"))

    def status():
        return client.get(OPS + "/health").json()["recording"]

    assert status()["status"] == "CURRENT"
    assert [s["age_ms"] for s in status()["lanes"]] == [14900, 14900]
    tape.now += 16000
    assert status()["status"] == "DEGRADED"
    tape.now += 30000
    assert status()["status"] == "LEASE_INVALID"
    assert db.one("SELECT state FROM quote_recordings")["state"] == "RUNNING"
    assert post(client, OPS + "/integrity", {})["catalogs"] == {
        "research": "OK",
        "fixed": "UNAVAILABLE",
    }


@pytest.mark.parametrize(
    "state,reason",
    [
        ("STOPPED", None),
        ("FAILED", "FEED_CHANGED"),
        ("FAILED", "HISTORY_CHANGED"),
        ("FAILED", "CLOCK_DISCONTINUITY"),
        ("INTERRUPTED", "SHUTDOWN"),
    ],
)
def test_never_reconnect_explicit_stop_or_integrity_failure(
    tape, client, state, reason
):
    enable(client)
    tape.start()
    rec.finish(tape.key, state, reason)
    tape.now += 15000
    assert not ops_policy.claim_recovery()


def test_competing_recovery_does_not_rewrite_parent(tape, client):
    enable(client)
    tape.start()
    parent = tape.key
    rec.finish(parent, "FAILED", "SOURCE_UNAVAILABLE")
    before = client.get("/api/market/recordings/" + parent + "/download").content
    tape.now += 4999
    assert not ops_policy.claim_recovery()
    tape.now += 1
    with ThreadPoolExecutor(4) as pool:
        jobs = [
            j for j in pool.map(lambda _: ops_policy.claim_recovery(), range(4)) if j
        ]
    assert len(jobs) == 1
    key, config = jobs[0]
    assert config.mode == "TICKS" and config.symbols == ["EURUSD"]
    old, new = [
        db.one("SELECT * FROM tick_runs WHERE recording_id=?", (k,))
        for k in [parent, key]
    ]
    assert old["cursor_ms"] == new["from_ms"] and old["until_ms"] == new["until_ms"]
    assert new["parent_id"] == parent
    assert (
        db.one("SELECT feed_id FROM quote_recordings WHERE id=?", (key,))["feed_id"]
        == "fixture-only"
    )
    tape.key = key
    tape.add()
    assert not ops_policy.claim_recovery()
    assert (
        client.get("/api/market/recordings/" + parent + "/download").content == before
    )
    assert not db.rows("SELECT * FROM forward_runs")
    assert client.get(OPS + "/health").json()["recording"]["status"] == "RECOVERY"


def test_expiry_backoff_budget_and_newer_stop(tape, client):
    enable(client)
    tape.start()
    tape.now += 46000
    for delay in [15000, 45000, 45000]:
        key, _ = ops_policy.claim_recovery()
        rec.finish(key, "FAILED", "SOURCE_TIMEOUT")
        tape.now += delay - 1
        assert ops_policy.claim_recovery() is None
        tape.now += 1
    assert not ops_policy.claim_recovery()
    assert len(db.rows("SELECT * FROM tick_runs")) == 4


def test_cancel_recovery_before_retry(tape, client):
    enable(client)
    tape.start()
    rec.finish(tape.key, "FAILED", "SOURCE_TIMEOUT")
    enable(client, revision=1, recovery=False)
    tape.now += 10000
    assert not ops_policy.claim_recovery()
    enable(client, revision=2)
    assert not ops_policy.claim_recovery()


def test_future_scheduled_attachment_matches_once(tape, client):
    version = post(client, "/api/strategies/v1", client.get(ROOT + "/template").json())[
        "version_id"
    ]
    tape.start()
    tape.run()
    ref = post(client, ROOT, tape.config(mode="BACKTEST", versions=[version]))["id"]
    while forward_store.step(ref):
        pass
    enable(client, template=ref)
    tape.now += 60000
    tape.start()
    ops_policy.attach()
    assert not db.rows("SELECT * FROM ops_starts")
    rec.finish(tape.key, "STOPPED")
    tape.now += 60000
    # Use the production schedule claim, with no terminal worker.
    from datetime import UTC, datetime

    at = datetime.fromtimestamp(tape.now / 1000, UTC).strftime("%H:%M")
    hub.save_schedule(
        hub.ScheduleUpdate(
            revision=0,
            enabled=True,
            utc=at,
            recording=rec.RecordingConfig(mode="TICKS", symbols=["EURUSD"], minutes=20),
        )
    )
    tape.key, _ = hub.claim_due()
    ops_policy.attach()
    assert not db.rows("SELECT * FROM ops_starts")
    tape.add()
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda _: ops_policy.attach(), range(3)))
    rows = db.rows("SELECT * FROM ops_starts")
    assert len(rows) == 1 and rows[0]["run"], rows
    info = client.get(ROOT + "/" + rows[0]["run"]).json()
    assert info["benchmark"]["id"] == ref
    assert info["strategies"][0]["version_id"] == version
    assert info["state"]["processed"] == 0
    assert len(db.rows("SELECT * FROM forward_runs")) == 2
    rec.finish(tape.key, "STOPPED")
    tape.now += 86_400_000
    # Next day's feed differs. Refuse it without silently changing strategies.
    tape.now -= 15000
    tape.key, _ = hub.claim_due()
    tape.add()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE quote_recordings SET feed_id='other' WHERE id=?", (tape.key,)
        )
    ops_policy.attach()
    ops_policy.attach()
    assert (
        "differ"
        in db.one("SELECT reason FROM ops_starts WHERE recording=?", (tape.key,))[
            "reason"
        ]
    )
    assert len(db.rows("SELECT * FROM forward_runs")) == 2


@pytest.mark.parametrize("count", [0, 512, 513, 1024, 1025, 50000])
def test_forward_history_hash_stays_compatible(count):
    from research_backend.app.strategy_evidence import fingerprint

    data = [
        ({"symbol": "FX/£", "attempt": 1}, []),
        (
            {"attempt": 2},
            [{"ms": i, "bid": 1.0254, "ordinal": i % 2} for i in range(count)],
        ),
        ({"attempt": 3}, [{"ms": count}]),
    ]
    assert forward_store.tape_digest(data) == fingerprint(data)


def test_recovery_never_steals_active_or_superseding_capture(tape, client):
    enable(client)
    prior = tape.start()
    rec.finish(prior, "FAILED", "SOURCE_TIMEOUT")
    tape.now += 7000
    other = tape.start()
    assert not ops_policy.claim_recovery()
    rec.finish(other, "STOPPED")
    tape.now += 6000
    assert not ops_policy.claim_recovery()
    assert len(db.rows("SELECT * FROM tick_runs")) == 2
