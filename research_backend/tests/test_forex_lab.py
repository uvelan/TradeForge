import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from research_backend.app import db
from research_backend.app import lab_worker as worker
from research_backend.app.lab_metrics import bootstrap, neighbors
from research_backend.tests.lab_fixture import window

ROOT = "/api/forex-lab"
STUDIES = ROOT + "/studies"
step = worker.step
discover = worker.discover


@pytest.fixture(autouse=True)
def manual(monkeypatch):
    monkeypatch.setattr(worker, "step", lambda: False)
    monkeypatch.setattr(worker, "discover", lambda: None)


def post(client, path, data):
    r = client.post(path, json=data)
    assert r.is_success, r.text
    return r.json()


def recipe(client):
    templates = client.get(ROOT + "/library").json()
    v = post(client, "/api/strategies/v1", templates[0])
    return {"name": "Gap retest study", "versions": [v["version_id"]], "risk_bps": [25, 50], "minimum": 1}


def study(client, n=1, **kwargs):
    body = recipe(client) | {"sessions": [window(i + 8) for i in range(n)]} | kwargs
    key = post(client, STUDIES, body)["id"]
    assert post(client, STUDIES, body)["id"] == key
    return STUDIES + "/" + key


def drain():
    for _ in range(40):
        if not step():
            return
    pytest.fail("Queue did not drain")


def test_walk_forward_and_journal(client):
    path = study(client, 4, train=1)
    drain()
    data = client.get(path).json()
    assert data["job"]["status"] == "COMPLETE", data["job"]
    result = data["report"]
    assert result["scope"] == "WALK_FORWARD"
    assert result["metrics"]["trades"] == 3
    assert result["metrics"]["net"] == sum(t["net"] for t in result["trades"])
    assert len(result["trials"]) == 7 and len(result["folds"]) == 3
    assert post(client, path + "/verify", {})["trials"] == 7
    assert all(f["trained_on"] == f["index"] for f in result["folds"])
    assert result["bootstrap"]["available"]
    assert result["neighbors"][0]["eligible"] == 0
    assert result["neighbors"][2]["eligible"] == 2
    assert client.get(path + "/trials/0/C01").json()["decisions"][-1]["state"]
    assert not db.rows("SELECT * FROM journal_entries")
    assert not db.rows("SELECT * FROM paper_events WHERE kind='ENTRY'")
    trade = result["trades"][0]
    lesson = {
        "revision": 0,
        "digest": data["digest"],
        "subject": trade["id"],
        "note": "Check spread cost",
        "tags": ["spread"],
        "disposition": "REVISE",
    }
    assert post(client, path + "/lessons", lesson) == post(client, path + "/lessons", lesson)
    assert client.post(path + "/lessons", json=lesson | {"note": "another"}).status_code == 409
    post(client, path + "/lessons", lesson | {"subject": "STUDY"})
    assert client.get(path).json()["reviews"]["repeated"] == {"spread": 2}
    query = {
        k: trade[k]
        for k in ("strategy", "symbol", "side", "opened", "spread", "stop_points", "target_points")
    }
    assert post(client, path + "/similar", query)["eligible"] == 0
    assert (
        post(client, path + "/similar", query | {"opened": trade["opened"] + 86400000})["outcome"]["trades"]
        == 3
    )


def test_no_trade_is_not_a_winner(client):
    path = study(client, 2, train=1, minimum=7)
    drain()
    report = client.get(path).json()["report"]
    assert report["folds"][0]["key"] is None
    assert report["metrics"]["trades"] == 0 and report["metrics"]["profit_factor"] is None
    assert not report["bootstrap"]["available"]


def test_lease_pause_race_and_restart(client):
    path = study(client)
    key, rev = worker.claim()
    assert not worker.claim()
    post(client, path + "/control", {"action": "PAUSE", "revision": rev})
    worker.work(key, rev)
    assert not db.rows("SELECT * FROM lab_trials")
    post(client, path + "/control", {"action": "RESUME", "revision": rev + 1})
    assert step()
    db.initialize()
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: step(), range(2)))
    data = client.get(path).json()
    assert data["job"]["status"] == "COMPLETE" and data["job"]["finished"] == 2
    assert data["report"]["scope"] == "IN_SAMPLE"
    assert client.post(path + "/control", json={"action": "CANCEL", "revision": rev}).status_code == 409
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute("DELETE FROM lab_trials")


def test_invalid_windows_and_grid(client):
    cfg = recipe(client)
    a, b = window(8), window(9)
    for command in [
        {"sessions": [a, a]},
        {"sessions": [b, a]},
        {"sessions": [a], "train": 1},
        {"sessions": [a], "risk_bps": [75]},
        {"sessions": [a], "risk_bps": [True]},
        {"sessions": [a], "iterations": 10001},
    ]:
        assert client.post(STUDIES, json=cfg | command).status_code in (409, 422)
    assert not db.rows("SELECT * FROM lab_studies")


def test_watch_cutoff_and_notifications(client):
    window(7)
    cfg = recipe(client)
    path = ROOT + "/watch"
    post(client, path, {"revision": 0, "config": cfg})
    window(8)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: discover(), range(2)))
    discover()
    assert len(db.rows("SELECT * FROM lab_occurrences")) == 1
    drain()
    assert client.get(ROOT + "/notices").json()["unread"] == 1
    row = client.get(ROOT + "/notices").json()["items"][0]
    for _ in range(2):
        post(client, ROOT + f"/notices/{row['id']}/ack", {})
    assert client.get(ROOT + "/notices").json()["unread"] == 0
    assert client.post(path, json={"revision": 0, "config": None}).status_code == 409
    post(client, path, {"revision": 1, "config": None})
    window(9)
    discover()
    assert len(db.rows("SELECT * FROM lab_studies")) == 1


def test_reproducible_bootstrap_and_no_future_neighbor():
    rows = [{"net": x, "trades": [1]} for x in (-100, 200, 0, 400)]
    assert bootstrap(rows, 9, 300) == bootstrap(rows, 9, 300)
    data = {
        "opened": 100000,
        "spread": 2,
        "stop_points": 30,
        "target_points": 100,
        "symbol": "GBPUSD",
        "side": "SELL",
        "strategy": "v",
    }
    trades = [dict(data, id=str(i), closed=i) for i in (50, 100000, 100001)]
    assert neighbors(trades, data)["ids"] == ["50"]


def test_holdout_cannot_change_development_or_prior_decisions(client):
    cfg = recipe(client)
    past = [window(8), window(9)]
    paths = []
    for final in [window(10), window(11, True)]:
        key = post(client, STUDIES, cfg | {"train": 1, "sessions": past + [final]})["id"]
        paths.append(STUDIES + "/" + key)
    drain()
    a, b = [client.get(p).json()["report"] for p in paths]
    assert a["leaderboard"] == b["leaderboard"]
    assert a["folds"][0] == b["folds"][0]
    assert a["folds"][-1]["key"] == b["folds"][-1]["key"]
    assert a["folds"][-1]["count"] != b["folds"][-1]["count"]
    assert a["neighbors"][0] == b["neighbors"][0]
    assert len([x for x in a["trials"] if x["index"] == 2]) == 1


def test_subsets_cost_stress_and_exit_grid(client):
    cfg = recipe(client)
    second = post(client, "/api/strategies/v1", client.get(ROOT + "/library").json()[2])
    cfg["versions"].append(second["version_id"])
    cfg.update(
        sessions=[window(8)],
        risk_bps=[25],
        targets=[2, 4],
        combinations="SUBSETS",
        extra_slippage=1,
        extra_fee=300,
    )
    assert client.post(STUDIES, json=cfg | {"targets": [1]}).status_code == 409
    path = STUDIES + "/" + post(client, STUDIES, cfg)["id"]
    drain()
    data = client.get(path).json()
    assert data["job"]["finished"] == 6
    assert data["report"]["metrics"]["fees"] > 0
    a, b = [client.get(path + "/trials/0/" + c).json() for c in ("C01", "C02")]
    assert a["trades"][0]["target_points"] == 200
    assert b["trades"][0]["target_points"] == 400
    assert a["decisions"] == b["decisions"]
    assert any(t["rejected"] > 0 for t in data["report"]["leaderboard"])


def test_daily_watch_waits_for_utc_and_ignores_duplicates(client, monkeypatch):
    cfg = recipe(client)
    post(client, ROOT + "/watch", {"revision": 0, "config": cfg, "daily_utc": "17:00"})
    key = window(8)
    base = 1704067200000
    with db.transaction() as conn:
        conn.execute("UPDATE paper_progress SET updated=? WHERE session=?", ((base + 1000) * 1000, key))
    monkeypatch.setattr(worker, "now", lambda: base + 16 * 3600000)
    discover()
    assert not db.rows("SELECT * FROM lab_occurrences")
    monkeypatch.setattr(worker, "now", lambda: base + 17 * 3600000)
    discover()
    discover()
    assert len(db.rows("SELECT * FROM lab_occurrences")) == 1


def test_expired_lease_fences_prior_worker_and_retry_stays_exact(client, monkeypatch):
    path = study(client)
    key, rev = worker.claim()
    with db.transaction() as conn:
        conn.execute("UPDATE lab_jobs SET lease_ms=0")
    next_job = worker.claim()
    assert next_job[1] > rev
    worker.work(key, rev)
    assert not db.rows("SELECT * FROM lab_trials")
    worker.work(*next_job)
    before = db.one("SELECT digest FROM lab_trials")["digest"]
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER reject_report BEFORE INSERT ON lab_reports
          BEGIN SELECT RAISE(ABORT,'fault'); END""")
    assert step()
    job = client.get(path).json()["job"]
    assert job["status"] == "FAILED" and job["finished"] == 1
    assert not db.rows("SELECT * FROM lab_reports")
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER reject_report")
    post(client, path + "/control", {"action": "RETRY", "revision": job["revision"]})
    drain()
    data = client.get(path).json()
    assert data["job"]["status"] == "COMPLETE"
    assert data["report"]["trials"][0]["proof"] == before


def test_every_template_saves_and_source_window_stays_read_only(client):
    from research_backend.app.portfolio_tape import instructions
    from research_backend.app.strategy_definitions import StrategyDefinitionV2

    templates = client.get(ROOT + "/library").json()
    assert len(templates) == 10
    for entry in templates:
        saved = post(client, "/api/strategies/v1", entry)
        instructions(StrategyDefinitionV2.model_validate(saved["definition"]))
    path = study(client, 2, train=1)
    original = db.rows("SELECT session,digest FROM paper_progress ORDER BY session")
    drain()
    assert client.get(path).json()["job"]["status"] == "COMPLETE"
    assert original == db.rows("SELECT session,digest FROM paper_progress ORDER BY session")


def test_source_reproduction_refuses_corrupt_pinned_tape(client):
    path = study(client)
    drain()
    with db.transaction() as conn:
        conn.execute("DROP TRIGGER protect_paper_blocks_update")
        conn.execute("UPDATE paper_blocks SET payload=X'00'")
    response = client.post(path + "/verify", json={})
    assert response.status_code == 409
