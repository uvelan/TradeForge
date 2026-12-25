"""Only synthetic JSON in a disposable profile. No connection to the local workers."""

import json

import pytest

from research_backend.app import agent_live_ai as live, config


def comparison():
    event = dict(at=100, symbol="EURUSD", status="BLOCKED", reason="VETO", private="secret")
    return dict(version=2, status="MONITORING", diagnostic_only=True, order_authority=False,
                updated_ms=200, ready=4, setups=1, private="secret",
                rows=[dict(arm=k, attempts=0, fills=0, open=0, pending=0, closed=0, wins=0,
                           net_cents=0, drawdown_cents=0, latest=event) for k in "ABCDEF"],
                reviewers={k: dict(count=0, approvals=0, errors=0, latency_ms=None)
                           for k in ("ml", "gemma", "bonsai", "secret")})


def test_overnight_has_separate_profile_and_strict_projection(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path)
    path = tmp_path / "ai-data" / "fx-overnight" / "status.json"
    path.parent.mkdir(parents=True)
    data = comparison()
    data.update(version=3, rows=[dict(data["rows"][0], arm=k) for k in "ABCDEFGHIJKL"])
    data["reviewers"]["quant"] = data["reviewers"]["ml"]
    path.write_text(json.dumps(data))
    view = live.comparison(201, overnight=True)
    assert "secret" not in json.dumps(view) and len(view["rows"]) == 12
    assert live.comparison(201) is None and live.project_comparison(data, 201) is None
    for changes in [dict(rows=data["rows"][:-1]), dict(order_authority=True), dict(version=2)]:
        assert live.project_comparison(data | changes, 201, overnight=True) is None


def test_only_public_comparison_fields_and_versioned_arms():
    panel = comparison()
    result = live.project_comparison(panel, 30_200)
    assert "secret" not in json.dumps(result) and result["status"] == "MONITORING"
    assert live.project_comparison(panel, 30_201)["status"] == "STALE"
    assert live.project_comparison(dict(panel, version=1), 200) is None
    legacy = dict(panel, version=1, rows=panel["rows"][:4])
    assert len(live.project_comparison(legacy, 200)["rows"]) == 4


@pytest.mark.parametrize("fields", [
    {"status": {"private": "secret"}}, {"ready": True}, {"setups": -1}, {"updated_ms": float("inf")},
    {"review_start_ms": 10**20}, {"order_authority": 0}, {"version": True},
])
def test_invalid_optional_projection_cannot_break_snapshot(fields):
    assert live.project_comparison(comparison() | fields, 201) is None


def test_invalid_event_date_cannot_reach_browser_formatter():
    panel = comparison()
    panel["rows"][0]["latest"]["at"] = 10**20
    assert live.project_comparison(panel, 201) is None


def test_completed_replay_does_not_freeze_paper_freshness(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path)
    path = tmp_path / "ai-data" / "fx-comparison" / "rejected-panel.json"
    path.parent.mkdir(parents=True)
    row = dict(symbol="EURUSD", side="BUY", entry_ms=100, entry=100_000, sl=99_900, tp=100_300,
               mark=100_300, mark_ms=150, outcome="TP", exit=100_299, net_cents=291)
    panel = dict(diagnostic_only=True, order_authority=False, updated_ms=200,
                 paper_ms=180, paper_status="MONITORING", status="COMPLETE",
                 tp=8, sl=0, open=0, rows=[row]*8, realized_cents=2328, net_cents=2328,
                 liquidation_cents=2328, paper=[dict(arm=k, open=0, closed=0, realized_cents=0,
                                                   floating_cents=0, net_cents=0) for k in "ABCDEF"])

    def read(**changes):
        path.write_text(json.dumps(panel | changes), encoding="utf-8")
        return live.rejected_panel(40_000)

    assert read()["status"] == "COMPLETE"
    assert read()["paper_status"] == "STALE"
    assert read(paper_status="STOPPED")["paper_status"] == "STOPPED"
    assert read(paper_status="STOPPED", paper_ms=40_001)["paper_status"] == "STALE"
    assert read(paper_status={"private": "secret"}) is None
    assert read(open=1, tp=7) is None
    assert read(rows=[row | {"mark_ms": 99}]*8) is None
