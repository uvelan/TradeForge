"""Acceptance for the saved strategy handoff to the existing Trade Plan form and journal."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest

from research_backend.app import db
from research_backend.tests.test_chart_snapshot_lanes import png_bytes
from scripts.midnight_strategy_fixture import write_fixture

BASE = "/api/strategies/v1"
DRAFT = "/api/midnight-strategy-plan/draft"
CASE = "46784a119dd5b99fd057"
CUTOFF = 1780899120


def counts():
    with db.transaction() as conn:
        return {k: conn.execute(f"SELECT count(*) FROM {k}").fetchone()[0] for k in
                ("trades", "plan_versions", "plan_paper_events", "midnight_operator_decisions", "journal_entries")}


@pytest.fixture
def saved_fixture(client, tmp_path, monkeypatch):
    manifest = write_fixture(tmp_path / "quotes")
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST", str(manifest))
    monkeypatch.setenv("TRADEFORGE_MIDNIGHT_QUOTES", str(manifest.parent))
    definition = next(t["definition"] for t in client.get(BASE + "/templates").json() if t["id"] == "midnight-fvg")
    saved = client.post(BASE, json=definition).json()
    path = f'{BASE}/{saved["strategy_id"]}/midnight-runs'
    request = {"version": 1, "day": "2026-06-08", "symbol": "GBPUSD"}
    return saved, path, request


def test_qualified_fixture_draft_save_retry_and_reopen(client, saved_fixture):
    saved, path, request = saved_fixture
    before = counts()
    run = client.post(path, json=request).json()
    assert run["input_kind"] == "fixture"
    assert client.post(path, json=request).json() == run
    ref = {"case_id": CASE, "run_id": run["run_id"], "at": CUTOFF}
    draft = client.get(DRAFT, params=ref).json()
    source = draft["strategy_evidence"]
    for key in ("version", "version_id", "strategy_id", "variant", "run_id", "symbol", "authority", "input_kind"):
        assert source[key] == run[key]
    assert source["entry"] == 133040 and source["stop"] == 133105 and source["target"] == 132912
    assert source["planned_R"] == 128 / 65
    original = draft["plan"]
    assert original["direction"] == "SELL" and original["entry"] == "1.3304"
    assert original["stop"] == "1.33105" and original["target"] == "1.32912"
    assert original["strategy_reference"] == ref
    assert client.get(DRAFT, params=ref | {"at": CUTOFF - 1}).status_code == 409
    assert client.post("/api/trades", json=original | {"symbol": "AUDUSD"}).status_code == 422
    assert counts() == before
    operator = original | {"entry": "1.33038"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: client.post("/api/trades", json=operator), range(2)))
    assert [r.status_code for r in replies] == [201, 201]
    trade = replies[0].json()
    assert trade == replies[1].json()
    assert client.post("/api/trades", json=original).status_code == 409
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM strategy_plan_origins").fetchone()[0] == 1
    reopened = client.get("/api/trades/" + trade["id"]).json()
    assert reopened["strategy_evidence"] == source
    assert reopened["versions"][0]["plan"]["entry"] == "1.33038"
    amended = operator | {"target": "1.32914"}
    changed = client.post(f'/api/trades/{trade["id"]}/revisions?expected_version=1', json=amended)
    assert changed.status_code == 200 and changed.json()["strategy_evidence"] == source
    assert changed.json()["versions"][1]["plan"] == operator
    assert counts() == before | {"trades": 1, "plan_versions": 2}
    locator = parse_qs(urlsplit(source["replay"]).query)
    assert locator["strategy_run"] == [run["run_id"]] and locator["version"] == ["1"]
    assert locator["case"] == [CASE] and locator["at"] == [str(CUTOFF)]
    replay = client.get(path + "/" + run["run_id"] + "/replay", params={"at": CUTOFF, "case": CASE}).json()
    assert replay["candles"][-1]["available_at"] == CUTOFF
    decision = next(c for c in replay["cases"] if c["id"] == CASE)
    assert decision["events"][-1] == {"at": CUTOFF, "state": "qualified"}


def test_upgrade_preserves_old_plan_foreign_keys_and_supports_aud(tmp_path, monkeypatch, plan):
    from research_backend.app.domain import create_trade, get_trade
    from research_backend.app.schemas import TradePlan

    path = tmp_path / "legacy.db"
    monkeypatch.setattr(db, "DATABASE", path)
    with sqlite3.connect(path) as conn:
        conn.executescript(db.SCHEMA.replace("'GBPUSD','AUDUSD','USDJPY'", "'GBPUSD','USDJPY'"))
        conn.execute("INSERT INTO trades VALUES ('legacy','GBPUSD','BUY','PLANNED','then','then')")
        legacy = dict(plan, symbol="GBPUSD")
        conn.execute("INSERT INTO plan_versions VALUES ('version','legacy',1,?,'then')", (json.dumps(legacy),))
    db.initialize()
    db.initialize()
    assert get_trade("legacy")["plan"] == legacy
    aud = create_trade(TradePlan.model_validate(dict(plan, symbol="AUDUSD")))
    assert aud["symbol"] == "AUDUSD" and "strategy_reference" not in aud["plan"]
    with db.transaction() as conn:
        assert list(conn.execute("PRAGMA foreign_key_check")) == []

@pytest.mark.parametrize("operation", ["create", "revise"])
def test_strategy_plan_rejects_unbound_attachments(client, saved_fixture, operation):
    _, path, request = saved_fixture
    run = client.post(path, json=request).json()
    ref = {"run_id": run["run_id"], "case_id": CASE, "at": CUTOFF}
    plan = client.get(DRAFT, params=ref).json()["plan"]
    endpoint = "/api/trades"
    if operation == "revise":
        trade = client.post(endpoint, json=plan).json()
        endpoint += "/" + trade["id"] + "/revisions?expected_version=1"
        # Revision provenance comes from the stored origin, even if the request omits it.
        plan.pop("strategy_reference")

    before = counts()
    for cutoff in (CUTOFF + 180, CUTOFF, None):
        capture = client.post("/api/chart-snapshots", json={
            "symbol": "GBPUSD", "timeframe": "M3", "source": "MT5_SAVED", "cutoff": cutoff,
            "png": base64.b64encode(png_bytes()).decode(),
        })
        assert capture.status_code == 201, capture.text
        response = client.post(endpoint, json=plan | {"snapshot_id": capture.json()["id"]})
        assert response.status_code == 422, response.text
        assert "saved Midnight run" in response.json()["detail"]

    signal = {"event_key": "c" * 64, "status": "SMT_CONFIRMED"}
    with db.transaction() as conn:
        payload = signal | {"provenance": {"timeframe": "M3", "primary": {"symbol": "GBPUSD"},
                                           "comparison": {"symbol": "AUDUSD"}}}
        conn.execute("INSERT INTO smt_event_history VALUES (?,?,?,?,?)",
                     (signal["event_key"], "external", signal["status"], CUTOFF + 180, json.dumps(payload)))
    response = client.post(endpoint, json=plan | {"signal_reference": signal})
    assert response.status_code == 422
    assert "saved Midnight run" in response.json()["detail"]
    assert counts() == before
