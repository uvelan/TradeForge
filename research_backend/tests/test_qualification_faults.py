"""Synthetic-only checks. The suite may neither inherit nor expose a profile."""
import json

import pytest

from scripts import qualification_faults as faults


def test_disposable_faults(monkeypatch):
    from research_backend.app import db
    from research_backend.app.markets import providers

    settings = db.DATABASE, providers._kite, providers._token, providers._token_expiry, providers.now
    monkeypatch.setenv("TRADEFORGE_KITE_API_KEY", "environment-sentinel")
    report = faults._replay()
    assert (db.DATABASE, providers._kite, providers._token, providers._token_expiry, providers.now) == settings
    assert report["status"] == "PASS" and report["mode"] == "SYNTHETIC"
    assert report["order_authority"] is False and "NO_MODEL_INFERENCE" in report["limitations"]
    assert "environment-sentinel" not in json.dumps(report) and "fictional" not in json.dumps(report)
    checks = {r["name"]: r for r in report["checks"]}
    assert checks["AUTH_EXPIRY"]["degraded"] == "LOGIN_REQUIRED"
    assert checks["AUTH_EXPIRY"]["old_pin"] == "BINDING_CHANGED"
    assert checks["STALE_PEER"]["orders"] == 0
    assert checks["STALE_PEER"]["recovered"] == "SIGNAL"
    assert checks["TRANSPORT_DROP"]["quantity_during_outage"] == 1000
    assert checks["TRANSPORT_DROP"]["net_usd_cents"] == -109
    assert checks["FAILED_MODEL"]["promotion_authority"] is False
    assert checks["FAILED_EVALUATOR"]["protection_before_failure"]
    assert report["timeline_digest"] == faults._digest(report["checks"])
    assert faults.run() == report


def test_missing_login_guard_is_detected(monkeypatch):
    from research_backend.app.markets import stream_sources

    monkeypatch.setattr(stream_sources, "_cash_binding", lambda *a: "ignored")
    with pytest.raises(faults.QualificationError, match="^AUTH_ACCEPTED$"):
        faults.run()


def test_fault_command_redacts_raw_errors(monkeypatch, capsys):
    def bad():
        raise ValueError("private detail")

    monkeypatch.setattr(faults, "_auth", bad)
    assert faults.main() == 1
    assert json.loads(capsys.readouterr().out) == dict(status="FAIL", mode="SYNTHETIC",
                                                        order_authority=False, reason="FAULT_REPLAY_FAILED")
