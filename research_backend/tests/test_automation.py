from concurrent.futures import ThreadPoolExecutor

import pytest
from automation_fixture import BARS, BASE, append, begin, seed

from research_backend.app import automation_worker as worker
from research_backend.app import db
from research_backend.app.automation_template import starter

ROOT = "/api/automation"
RUNS = ROOT + "/runs"
STRATEGY = "/api/strategies/v1"
INPUTS = {
    "equity_usd": "10000",
    "pip_value_per_lot_usd": "10",
    "open_risk_pct": "0",
    "session_loss_pct": "0",
    "hypothesis": "Gap retest holds through the next minute",
}


def post(client, url, body):
    response = client.post(url, json=body)
    assert response.is_success, response.text
    return response.json()


def bind(client, key, definition=None):
    row = post(client, STRATEGY, definition or starter())
    return dict(
        recording_id=key,
        **{k: row[k] for k in ("version", "strategy_id", "version_id", "configuration_fingerprint")},
    )


def drain():
    for _ in range(100):
        job = pending()
        if not job:
            return
        worker.advance(job)
    pytest.fail("Worker failed to drain")


pending = worker.pending


@pytest.fixture(autouse=True)
def manual(monkeypatch):
    monkeypatch.setattr(worker, "pending", lambda: None)


def scan(client):
    key = seed()["id"]
    item = bind(client, key)
    run = post(client, RUNS, item)
    assert post(client, RUNS, item)["duplicate_starts"] == 1
    drain()
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert result["run"]["status"] == "COMPLETE"
    assert len(result["items"]) == 11
    latest = result["items"][0]
    assert latest["state"] == "TRIGGER_QUALIFIED", result["stats"]
    return item, latest


def test_plan_and_pass(client):
    _item, latest = scan(client)
    endpoint = ROOT + "/decisions/" + latest["id"]
    trace = client.get(endpoint).json()["trace"]
    assert trace["simulation"]
    assert trace["rules"][0]["evidence_reference"]["source_authority"] == "RECORDING_SIMULATED_AVAILABILITY"
    assert "VERIFIED_ARCHIVE_SIMULATED_AVAILABILITY" not in str(trace)
    for bad in [
        {"session_loss_pct": "1.51"},
        {"open_risk_pct": "0.51"},
        {"equity_usd": None},
        {"pip_value_per_lot_usd": 0},
        {"entry": "5"},
    ]:
        assert client.post(endpoint + "/draft", json=INPUTS | bad).status_code == 422
    draft = post(client, endpoint + "/draft", INPUTS)
    assert draft["risk"]["illustrative_lots"] == "0.50"
    body = {"kind": "PLAN", "inputs": INPUTS, "draft_id": draft["draft_id"], "note": "Retest confirmed"}
    assert client.post(endpoint + "/resolve", json=body | {"draft_id": "wrong"}).status_code == 409
    saved = post(client, endpoint + "/resolve", body)
    assert saved == post(client, endpoint + "/resolve", body)
    assert client.post(endpoint + "/resolve", json={"kind": "PASS", "note": "decline"}).status_code == 409
    trade = saved["trade_id"]
    assert client.get("/api/trades").json()[0]["recording_origin"]["decision_id"] == latest["id"]
    assert client.get("/api/trades?pre_trade_eligible=true").json() == []
    assert (
        client.post("/api/trades/" + trade + "/revisions?expected_version=1", json=draft["plan"]).status_code
        == 409
    )
    assert (
        client.post("/api/trades/" + trade + "/close", json={"pnl_usd": "10", "result_r": "2"}).status_code
        == 409
    )
    assert client.get("/api/trades/" + trade).json()["recording_origin"]["decision_id"] == latest["id"]
    blocked = client.post(
        "/api/paper/plans/" + trade + "/actions",
        json={
            "version": 1,
            "sequence": 1,
            "kind": "ENTRY",
            "quantity_eur": 1000,
            "decision_ms": latest["end_ms"] + 1,
        },
    )
    assert blocked.status_code == 409 and "BI5" in blocked.text
    assert db.rows("SELECT * FROM plan_paper_events") == []
    old = db.one("SELECT id FROM automation_decisions ORDER BY closed_ms LIMIT 1")
    path = ROOT + "/decisions/" + old["id"]
    assert client.post(path + "/draft", json=INPUTS).status_code == 409
    reason = {"kind": "PASS", "note": "Missing history"}
    assert post(client, path + "/resolve", reason) == post(client, path + "/resolve", reason)
    assert len(db.rows("SELECT * FROM journal_entries")) == 2


def test_incremental_restart_race_and_edit(client):
    key = begin()
    append(key, BARS[:2])
    item = bind(client, key)
    run = post(client, RUNS, item)
    assert run["origin"] == "MONITOR"
    endpoint = f"{RUNS}/{run['id']}"
    job = pending()
    pause = post(client, endpoint + "/control", {"action": "pause", "generation": 0})
    worker.advance(job)
    assert not pending() and not db.rows("SELECT * FROM automation_steps")
    assert client.post(endpoint + "/control", json={"action": "resume", "generation": 0}).status_code == 409
    post(client, endpoint + "/control", {"action": "resume", "generation": pause["generation"]})
    drain()
    post(
        client,
        STRATEGY + "/" + item["strategy_id"] + "/revisions",
        {"expected_version": 1, "definition": starter() | {"name": "Edited study"}},
    )
    append(key, BARS[2:8])
    job = pending()
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(worker.advance, [job, job]))
    db.initialize()
    append(key, BARS[8:])
    drain()
    scan_run = post(client, endpoint + "/compare", {})
    assert scan_run["origin"] == "SCAN"
    drain()
    result = client.get(endpoint).json()
    assert result["run"]["version"] == 1
    assert result["comparison"] == {
        "other": scan_run["id"],
        "status": "COMPLETE",
        "equal": 11,
        "missing": 0,
        "different": 0,
        "first": None,
    }
    assert len(db.rows("SELECT * FROM automation_decisions")) == 11
    first = result["items"][-1]
    url = "/api/market/engine/sessions/" + key + "/frame?decision_id=" + first["id"]
    snap = client.get(url).json()
    assert (
        snap["state"] == "SNAPSHOT"
        and snap["total"] == first["position"]
        and snap["end_ms"] == first["end_ms"]
    )
    assert client.get(url + "&position=1").json()["total"] == first["position"]
    assert client.get(url + "&position=44").status_code >= 400
    assert client.get(url.replace(key, seed()["id"])).status_code == 404


@pytest.mark.parametrize("london", [False, True])
def test_crt_smt_prefix(client, london):
    from test_strategy_evaluator import ready_entry

    data = ready_entry()
    for role in ("primary", "comparison"):
        data["instruments"][role].update(source="MT5_SAVED", modeled_delay_seconds=0)
    bars = [BARS[0]] * 66
    symbols = ("EURUSD", "GBPUSD")
    key = begin(bars, symbols)
    append(key, bars, symbols)
    item = bind(client, key, data) | {"london": london}
    run = post(client, RUNS, item)
    drain()
    result = client.get(f"{RUNS}/{run['id']}").json()
    last = result["items"][0]
    assert last["state"] != "BLOCKED", last
    detail = client.get(ROOT + "/decisions/" + last["id"]).json()["trace"]
    assert detail["producers"]
    assert ("london" in detail) == london
    assert all("VERIFIED_ARCHIVE_SIMULATED_AVAILABILITY" not in str(row) for row in detail["producers"])
    assert post(client, ROOT + "/compatibility", item)["warmup"] == 60


def test_policy_disabled_by_default_and_feed_pinned(client):
    item = bind(client, seed()["id"])
    path = ROOT + "/policy"
    assert not client.get(path).json()["enabled"]
    assert (
        client.post(ROOT + "/compatibility", json=item | {"configuration_fingerprint": "wrong"}).status_code
        == 409
    )
    assert client.post(ROOT + "/compatibility", json=item | {"london": True}).status_code == 409
    assert post(client, path, {"revision": 0, "selection": item})["enabled"]
    assert client.post(path, json={"revision": 0, "selection": None}).status_code == 409
    key = begin()
    append(key, feed="other-feed")
    job = pending()
    with pytest.raises(ValueError, match="Feed unavailable") as exc:
        worker.advance(job)
    worker.fail(job, str(exc.value), "BLOCKED")
    assert client.get(RUNS).json()[0]["status"] == "BLOCKED"
    assert not db.rows("SELECT * FROM automation_steps")
    second = seed()["id"]
    drain()
    assert client.get(RUNS).json()[0]["recording_id"] == second
    assert client.get(RUNS).json()[0]["status"] == "COMPLETE"
    assert not post(client, path, {"revision": 1, "selection": None})["enabled"]
    seed()
    assert len(client.get(RUNS).json()) == 2


def test_failed_publication_rolls_back_before_retry(client):
    import sqlite3

    run = post(client, RUNS, bind(client, seed()["id"]))
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER break_publish BEFORE INSERT ON automation_steps
            WHEN (SELECT COUNT(*) FROM automation_steps)>1 BEGIN SELECT RAISE(ABORT,'rollback'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="rollback"):
        worker.advance(run)
    for table in ("automation_minutes", "automation_steps", "automation_decisions"):
        assert db.rows(f"SELECT * FROM {table}") == []
    worker.fail(run, "interrupted")
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER break_publish")
    retry = post(client, f"{RUNS}/{run['id']}/control", {"action": "retry", "generation": 1})
    assert retry["processed_ms"] == BASE and retry["retries"] == 1
    drain()
    assert len(db.rows("SELECT * FROM automation_steps")) == 11


@pytest.mark.parametrize(
    "change,expected", [((), "INSUFFICIENT_EVIDENCE"), ((101, 102, 97, 100), "INVALIDATED")]
)
def test_gap_and_invalidation_never_qualify(client, change, expected):
    key = begin()
    append(key, BARS[:10] + [change, BARS[-1]])
    run = post(client, RUNS, bind(client, key))
    drain()
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert result["items"][0]["state"] == expected
    assert not any(s["state"] == "TRIGGER_QUALIFIED" for s in result["items"])


def test_empty_confirmation_late_and_equal_time(client):
    from research_backend.app import quote_recording as rec
    from research_backend.app import tick_capture, tick_history

    key = begin()
    append(key, BARS[:1])
    window = tick_capture.next_window(key, rec.now_ms())
    stamp = window.cursor - 1
    rows = [
        tick_history.Tick("EURUSD", stamp, stamp, stamp + 1, i, price, price + 0.0002, 0.0, 0, 0.0, 6)
        for i, price in enumerate((1.10, 1.12))
    ]
    tick_capture.commit(window, "fixture-only", rows)
    tick_capture.commit(tick_capture.next_window(key, rec.now_ms()), "fixture-only", [])
    append(key, [()] + BARS[3:])
    run = post(client, RUNS, bind(client, key))
    drain()
    items = client.get(f"{RUNS}/{run['id']}").json()["items"]
    assert items[-1]["position"] == items[-2]["position"] == 6
    assert items[-1]["end_ms"] < items[-2]["end_ms"]
    assert "Missing complete M1" in items[-2]["reason"]
    assert (
        db.one(
            "SELECT json_extract(payload,'$.bid.close') AS price FROM automation_minutes ORDER BY minute LIMIT 1"
        )["price"]
        == 1.12
    )


def test_real_process_restart(client):
    import os
    import subprocess
    import sys
    from pathlib import Path

    run = post(client, RUNS, bind(client, seed()["id"]))
    command = """import sys
from pathlib import Path
from research_backend.app import db,automation_worker
db.DATABASE=Path(sys.argv[1])
db.initialize()
automation_worker.advance(automation_worker.pending())
"""

    def process():
        subprocess.run(
            [sys.executable, "-c", command, str(db.DATABASE)],
            check=True,
            timeout=60,
            env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2])),
        )

    process()
    before = db.rows("SELECT * FROM automation_steps ORDER BY closed_ms")
    assert len(before) == worker.BATCH
    process()
    after = db.rows("SELECT * FROM automation_steps ORDER BY closed_ms")
    assert len(after) == 11 and after[: len(before)] == before
    assert client.get(f"{RUNS}/{run['id']}").json()["run"]["status"] == "COMPLETE"


def test_blocked_compatibility_peer_gap_and_clipped_start(client):
    from test_strategy_evaluator import ready_entry

    data = ready_entry()
    for role in ("primary", "comparison"):
        data["instruments"][role].update(source="MT5_SAVED", modeled_delay_seconds=0)
    selection = bind(client, seed()["id"], data)
    response = client.post(ROOT + "/compatibility", json=selection)
    assert response.status_code == 409 and "GBPUSD" in response.text
    key = begin(symbols=("EURUSD", "GBPUSD"), base=BASE + 1000)
    append(key)
    run = post(client, RUNS, selection | {"recording_id": key})
    drain()
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert all("GBPUSD" in s["reason"] for s in result["items"])
    item = bind(client, key)
    run = post(client, RUNS, item)
    drain()
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert result["items"][-1]["reason"] == "Clipped start"


def test_simulation_rejects_strict_and_non_recording_sources():
    from research_backend.app.automation_source import validate
    from research_backend.app.strategy_definitions import validate_definition

    raw = starter()
    raw["availability_modes"] = ["STRICT_RECORDED"]
    with pytest.raises(ValueError, match="attested arrivals"):
        validate({"definition": raw, "status": "READY_FOR_EVALUATION"})
    raw = starter()
    raw["instruments"]["primary"]["source"] = "DUKASCOPY_SAVED"
    result = validate_definition(raw)
    assert result["valid"]
    with pytest.raises(ValueError, match="MT5 saved BID"):
        validate(dict(result, status="READY_FOR_EVALUATION"))


def test_supervise_retries_transient_sqlite_locks_without_failing_run(monkeypatch):
    import asyncio
    import sqlite3

    class _FakeLockError(sqlite3.OperationalError):
        def __init__(self, msg, code):
            super().__init__(msg)
            self.sqlite_errorcode = code

    calls = {"advance": 0, "fail": 0}
    stop = asyncio.Event()
    job = {"id": 1, "generation": 0}

    monkeypatch.setattr(worker, "pending", lambda: job)

    def flaky_advance(_job):
        calls["advance"] += 1
        if calls["advance"] == 1:
            raise _FakeLockError("database is locked", sqlite3.SQLITE_BUSY)
        if calls["advance"] == 2:
            raise _FakeLockError("database table is locked", sqlite3.SQLITE_LOCKED | (1 << 8))
        stop.set()

    def unexpected_fail(*_args, **_kwargs):
        calls["fail"] += 1

    monkeypatch.setattr(worker, "advance", flaky_advance)
    monkeypatch.setattr(worker, "fail", unexpected_fail)
    asyncio.run(worker.supervise(stop))
    assert calls["advance"] == 3
    assert calls["fail"] == 0


def test_supervise_exponential_lock_backoff_escalation_and_reset(monkeypatch, caplog):
    import asyncio
    import logging
    import sqlite3

    class _FakeLockError(sqlite3.OperationalError):
        def __init__(self, msg, code):
            super().__init__(msg)
            self.sqlite_errorcode = code

    stop = asyncio.Event()
    delays = []
    steps = iter(["lock"] * 7 + ["idle", "lock", "stop"])

    def fake_pending():
        action = next(steps)
        if action == "stop":
            stop.set()
            return None
        if action == "idle":
            return None
        raise _FakeLockError("database is locked", sqlite3.SQLITE_BUSY)

    async def fake_wait_for(coro, timeout):
        coro.close()
        delays.append(timeout)

    monkeypatch.setattr(worker, "pending", fake_pending)
    monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)
    with caplog.at_level(logging.WARNING, logger=worker.__name__):
        asyncio.run(worker.supervise(stop))

    assert delays == [1, 2, 4, 8, 16, 30, 30, 1, 1, 1]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(warnings) == 5  # streaks 1..4 plus post-reset streak 1
    assert len(errors) == 3  # streaks 5, 6, 7
