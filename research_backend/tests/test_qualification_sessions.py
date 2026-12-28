"""Qualification against pinned historical clocks, without operator or provider access."""
import json
import os

import pytest

from scripts import qualification_sessions as replay


def test_isolation_leaves_unrelated_environment_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADEFORGE_TEST_INPUT", "original")
    changed = []
    original = os.unsetenv

    def track(name):
        changed.append(os.fsdecode(name))
        original(name)

    monkeypatch.setattr(os, "unsetenv", track)
    with pytest.raises(RuntimeError):
        with replay._profile_environment(tmp_path):
            assert "TRADEFORGE_TEST_INPUT" not in os.environ
            assert os.environ["TRADEFORGE_STORAGE"] == str(tmp_path)
            raise RuntimeError
    assert os.environ["TRADEFORGE_TEST_INPUT"] == "original"
    assert "TRADEFORGE_TEST_INPUT" in changed and "PATH" not in changed


def test_accelerated_sessions():
    evidence = replay.run()
    assert evidence["mode"] == "SYNTHETIC" and evidence["status"] == "PASS"
    assert evidence["order_authority"] is False and evidence["days"] == 22
    calendar, mixed, fx = evidence["checks"]
    assert calendar["holidays"] == ["2025-10-22", "2025-11-05"]
    assert calendar["weekends"] == 6 and calendar["unknown_bse"] == 20  # Muhurat and synthetic break verified
    assert calendar["late_starts"] == 14
    assert len(calendar["nse_goal_probes"]) == 14
    assert "NSE:2025-10-21" in calendar["nse_goal_probes"]
    assert "NSE:2025-10-22" not in calendar["nse_goal_probes"]
    assert calendar["boundaries"][1]["open_ms"] - calendar["boundaries"][0]["open_ms"] == 169*3600_000
    assert calendar["special"][1][0] == "OPEN_REVIEW"
    assert mixed["issuer_locked"] in ("NSE", "BSE")
    assert sum(r["wins"] for r in mixed["lanes"].values()) == 3
    assert mixed["lanes"][mixed["issuer_locked"]]["reason"] == "ISSUER_LOCK"
    assert len(fx["locks"]) == len(set(fx["locks"])) == 16
    assert fx["locks"][0] == "FX:2025-10-19" and fx["locks"][-1] == "FX:2025-11-09"
    assert "FX:2025-11-02" in fx["locks"]
    assert fx["stream"]["gaps"] == 15
    assert evidence["timeline_digest"] == replay._digest(evidence["checks"])
    assert json.loads(json.dumps(evidence)) == evidence
    assert replay.run() == evidence


def test_wrong_session_fails_and_restores_profile(monkeypatch):
    from research_backend.app import db, paper_goals
    from research_backend.app.markets import providers

    prior = db.DATABASE, providers.now, providers.env
    expected = paper_goals.session_id

    def fault(item, stamp):
        original = expected(item, stamp)
        return "FX:2025-11-01" if original == "FX:2025-11-02" else original

    monkeypatch.setattr(paper_goals, "session_id", fault)
    with pytest.raises(RuntimeError, match="^SESSION_ID$"):
        replay.run()
    assert (db.DATABASE, providers.now, providers.env) == prior


def test_cli_sanitizes_unexpected_failure(monkeypatch, capsys):
    def fail():
        raise OSError("sensitive environment details")

    monkeypatch.setattr(replay, "_replay", fail)
    assert replay.main() == 1
    assert json.loads(capsys.readouterr().out) == {
        "mode": "SYNTHETIC", "status": "FAIL", "order_authority": False,
        "reason": "SESSION_REPLAY_FAILED",
    }
