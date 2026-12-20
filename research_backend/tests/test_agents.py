"""A real worker sequence on a disposable, fenced paper stream."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_paper_runtime import isolated, prepare, refresh
from research_backend.app import agent_rank, candidate_trials, db, paper_desk, shadow_review
from research_backend.app.markets import routes

ROOT = "/api/markets/agents"


def client():
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app, client=("127.0.0.1", 1000), base_url="http://127.0.0.1:8000")


def test_empty_private_and_read_only():
    api = client()
    response = api.get(ROOT)
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["events"] == [] and result["order_authority"] is False
    assert result["health"]["rank"] == "OFF"
    assert api.get(ROOT+"?stream=bogus").status_code == 422
    assert api.get(ROOT+"?stream=rank&before="+"a"*64).status_code == 409
    assert api.post(ROOT).status_code == 405
    assert api.get(ROOT, headers={"host":"example.org"}).status_code == 403


def test_smt_uses_verified_receipt_time_and_excludes_simulations(monkeypatch):
    sample = dict(event_key="a"*64, status="SMT_CONFIRMED", direction="bullish",
                  transitions=[dict(time=1000, status="SMT_CONFIRMED")],
                  alert_recorded_at=1200, provenance=dict(authority="VERIFIED_MT5_CAPTURE",
                  timeframe="H1", primary=dict(symbol="EURUSD"), comparison=dict(symbol="GBPUSD")))
    simulated = dict(sample, provenance=dict(sample["provenance"], authority="HISTORICAL_SIMULATION"))
    monkeypatch.setattr(routes.agents.indicator_routes, "active_alerts", lambda limit: [sample, simulated])
    event, = client().get(ROOT).json()["events"]
    assert (event["agent"], event["at"], event["peer"]) == ("smt", 1200000, "GBPUSD")


def test_history_chart_and_shadow_join(monkeypatch):
    s = prepare(monkeypatch, ("EURUSD", "AUDUSD"))
    refresh(s)
    assert candidate_trials.advance(paper_desk.FX) == 2
    assert agent_rank.advance()
    s.tick()
    refresh(s)
    s.tick({"AUDUSD":110346, "EURUSD":110346})
    refresh(s)
    s.now += 331000
    assert shadow_review.advance() and shadow_review.advance()
    api = client()
    before = db.rows("SELECT id FROM desk_report ORDER BY id")
    body = api.get(ROOT).json()
    assert "account" not in str(body) and "stream_id" not in str(body)
    rows = body["events"]
    assert len(set(r["id"] for r in rows)) == len(rows)
    assert {r["agent"] for r in rows} == {"paper", "trial", "rank", "shadow"}
    for event in rows:
        if event["agent"] == "rank":
            chart = api.get(ROOT+"/chart/"+event["trial"]).json()
            assert chart["symbol"] == event["symbol"] and chart["at"] == event["at"]
            assert chart["bars"] and chart["bars"][-1]["time"]+60000 <= chart["at"]
            assert event["score"] is None and event["reason"] == "INSUFFICIENT_EVIDENCE"
    assert db.rows("SELECT id FROM desk_report ORDER BY id") == before
    monkeypatch.setattr(routes.agents, "PAGE", 1)
    first = api.get(ROOT+"?stream=trial").json()
    second = api.get(ROOT+"?stream=trial&before="+first["next"]["trial"]).json()
    assert first["events"][0]["symbol"] != second["events"][0]["symbol"]
    assert not second["next"]


def test_open_review_counts_only_admitted_sessions(monkeypatch):
    from types import SimpleNamespace
    from test_walk_review import setup
    from research_backend.app import walk_review

    session, _, _, trial = setup(monkeypatch)
    session.now += 86400000*10
    assert walk_review.advance()
    api = client()
    api.app.state.paper_worker = SimpleNamespace(health="MONITORING")
    body = api.get(ROOT).json()
    review, = body["reviews"]
    assert review["symbol"] == trial["sample"]["symbol"]
    assert review["count"] == 0 and review["target"] == walk_review.SESSIONS
    assert review["updated"] is None
    assert body["lanes"][0]["symbol"] == review["symbol"]
    assert "account" not in str(body) and "stream_id" not in str(body)
