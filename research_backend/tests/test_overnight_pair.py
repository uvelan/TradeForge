"""Synthetic checks for paired, isolated paper books."""
import json
from types import SimpleNamespace

import pytest

from research_backend.app import agent_live_ai as api
from research_backend.tests.test_overnight_policies import _rev, _vote, NOW, RISK, WEIGHTS
from scripts import overnight_pair as pair, overnight_trained as trained, ai_comparison as cmp


def frozen():
    return dict(candidate=dict(cutoffs=dict(B=-.11, C=-.11, D=-.12, I=-.12), k_min_moves=[20, 0]),
                model=dict(study_threshold=.405), weights=WEIGHTS)


def test_arm_thresholds_are_isolated():
    row = _rev(ml=_vote("SKIP", "BELOW_CUTOFF", score=-.115), gemma=_vote(), bonsai=_vote())
    assert trained.inputs("B", row, frozen())["ml"]["verdict"] == "SKIP"
    assert trained.inputs("C", row, frozen())["ml"]["verdict"] == "SKIP"
    assert trained.inputs("D", row, frozen())["ml"]["verdict"] == "PASS"
    assert trained.decide("I", row, frozen(), NOW, RISK)["verdict"] == "PASS"
    assert row["ml"]["verdict"] == "SKIP"
    assert trained.inputs("D", row, {}) is row
    for reason in ("COST_LIMIT", "UNAVAILABLE", "EXPIRED", "RISK_FILTER"):
        blocked = _rev(ml=_vote("SKIP", reason, score=.5))
        assert trained.inputs("B", blocked, frozen())["ml"]["verdict"] == "SKIP"


def test_regime_and_quorum():
    ml = _vote("SKIP", "BELOW_CUTOFF", score=-.1)
    assert trained.decide("K", _rev(ml=ml), frozen(), NOW, RISK)["verdict"] == "SKIP"
    assert trained.decide("K", _rev(ml=ml, m15=21), frozen(), NOW, RISK)["verdict"] == "PASS"
    row = _rev(ml=ml, gemma=_vote(), bonsai=_vote(), quant=_vote("SKIP"))
    assert trained.decide("L", row, frozen(), NOW, RISK)["verdict"] == "PASS"
    assert trained.decide("L", _rev(ml=ml, gemma=_vote()), frozen(), NOW, RISK) is None


def test_mirror_excludes_old_signals_and_never_copies_control_decisions(monkeypatch):
    monkeypatch.setattr(trained.model, "vote", lambda *args: dict(score=.41, verdict="SKIP"))
    source = dict(facts=dict(close_ms=10), at=11, H=dict(verdict="SKIP"), quant=dict(error="UNAVAILABLE"))
    s = dict(started_ms=10, research=frozen(), reviews={})
    ctrl = dict(reviews=dict(old=dict(facts=dict(close_ms=9)), new=source))
    pair.mirror(s, ctrl)
    assert list(s["reviews"]) == ["new"]
    assert "H" not in s["reviews"]["new"]
    assert s["reviews"]["new"]["quant"]["verdict"] == "PASS"
    assert source["quant"] == {"error":"UNAVAILABLE"}
    source["at"] = 12
    with pytest.raises(ValueError):
        pair.mirror(s, ctrl)
    assert cmp.Book.review(SimpleNamespace(records={}, research=frozen()), dict(close_ms=12, bars=[], side="BUY"),
                           dict(quote=None, item=dict(identity="missing"))) is True


def test_pair_counts_preserve_source_and_separate_review_expiry_from_admission():
    row = _rev(ml=_vote("SKIP", "BELOW_CUTOFF", score=-.115), gemma=_vote(), bonsai=_vote())
    late = _rev(ml=_vote(), gemma=_vote(finished_ms=NOW+100000), bonsai=_vote())
    book = dict(actions=[dict(at=NOW, result=dict(status="RESERVED")),
                         dict(at=NOW+1, result=dict(status="CANCELLED"))],
                events=[dict(at=NOW, reason="NO_RETEST"), dict(at=NOW+2, reason="FVG_INVALIDATED")])
    s = dict(research=frozen(), reviews=dict(a=row,b=late), books=dict(C=book,D=book))
    assert pair.decision_counts(s, "D", NOW) == dict(passed=1, reserved=1, cancelled=0, no_retest=1, invalidated=0, stale=0)
    assert pair.decision_counts(s, "C", NOW+110000)["passed"] == 0
    assert pair.decision_counts(s, "D", NOW+110000)["cancelled"] == 1
    assert row["ml"]["verdict"] == "SKIP"


@pytest.mark.parametrize("extra", [
    dict(score=float("nan")), dict(score="0.12"), dict(score=True),
    dict(score=.20, error="UNAVAILABLE"), dict(score=.20, late={}), {},
])
def test_bad_control_pass_cannot_open_a_candidate(extra):
    row = _rev(ml=_vote("PASS", "ABOVE_CUTOFF", **extra))
    assert trained.inputs("B", row, frozen())["ml"]["verdict"] == "SKIP"
    assert row["ml"]["verdict"] == "PASS"


@pytest.mark.parametrize("missing", ["control", "policy", "demo"])
def test_restart_keeps_existing_positions_protected_when_admissions_fail(tmp_path, monkeypatch, missing):
    folder = tmp_path/"candidate"/"2026-12-24"
    folder.mkdir(parents=True)
    (folder/"book.json").touch()
    monkeypatch.setattr(pair, "ROOT", folder.parent)
    monkeypatch.setattr(cmp, "OVERNIGHT", tmp_path/"control")
    monkeypatch.setattr(cmp.providers, "now", lambda: NOW)
    monkeypatch.setattr(pair.overnight, "inspect_desk", lambda: dict(
        ready=True, mode="PAPER", demo=missing != "demo", order_authority=False))
    def read(*args):
        if missing == "control":
            raise FileNotFoundError
        return dict(status="MONITORING", run="x", updated_ms=NOW, started_ms=NOW-100, config={}, reviews={})
    def policy(*args):
        if missing == "policy":
            raise ValueError("policy changed")
        return {"candidate": {}}
    monkeypatch.setattr(pair, "source", read)
    monkeypatch.setattr(pair, "pin", policy)
    prior = dict(run="x", config={}, control_started_ms=NOW-100, research={"candidate": {}},
                 reviews={}, status="MONITORING", books={"B":dict(state=dict(positions={"id":{}},pending={},unsettled=[]))})
    monkeypatch.setattr(cmp, "_checkpoint", lambda p: prior)
    monkeypatch.setattr(cmp, "start", lambda *a,**k: (prior, object()))
    class Protected(Exception):
        pass
    def tick(s, config, stop, *, protect_only):
        assert protect_only and s is prior
        raise Protected
    monkeypatch.setattr(cmp, "tick", tick)
    with pytest.raises(Protected):
        pair.watch(folder, None, "sha")


def test_candidate_rejects_unverified_settings(tmp_path):
    p = tmp_path/"candidate.json"
    p.write_text("{}")
    with pytest.raises(ValueError, match="Unverified"):
        pair.pin(p, "different", "run", NOW)


def test_paired_panel_strips_metadata_checks_session_and_expires_marks(tmp_path, monkeypatch):
    monkeypatch.setattr(api.config, "MARKET_DIR", tmp_path)
    path = tmp_path/"ai-data"/"fx-candidate"/"paired.json"
    path.parent.mkdir(parents=True)
    trade = dict(opened_ms=120, closed_ms=None, cents=2, mark_ms=140, side="BUY", symbol="EURUSD")
    book = dict(started_ms=100, updated_ms=150, status="MONITORING", ready=4, setups=1,
                rows=[dict(arm=a, priced=True, pending=0, secret="secret", trades=[trade,dict(trade,closed_ms=130,mark_ms=None)])
                      for a in "ABCDEFGHIJKL"])
    data = dict(diagnostic_only=True, order_authority=False, updated_ms=150, current=book,
                trained=dict(book, started_ms=110))
    path.write_text(json.dumps(data))
    assert api.paired(150, 101) is None
    assert "secret" not in json.dumps(api.paired(150, 100))
    row = api.paired(10160, 100)["trained"]["rows"][0]
    assert not row["priced"] and [t["cents"] for t in row["trades"]] == [None, 2]
    for corrupt in (dict(order_authority=True), dict(diagnostic_only=False), dict(current=dict(book,rows=book["rows"][:-1]))):
        path.write_text(json.dumps(dict(data, **corrupt)))
        assert api.paired(150, 100) is None
