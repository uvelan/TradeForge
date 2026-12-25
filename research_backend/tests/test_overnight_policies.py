# research_backend/tests/test_overnight_policies.py
import re
from types import MappingProxyType
import pytest
from scripts.overnight_policies import decide

T0 = 1_700_000_000_000
AT = T0 + 1_000
NOW = T0 + 5_000
RISK = MappingProxyType({"open": 1, "pending": 0, "gross_risk_bps": 100, "unpriced": False})
WEIGHTS = MappingProxyType({"ml": 0.3, "gemma": 0.2, "bonsai": 0.2, "quant": 0.3})


def _bars(side="BUY"):
    if side == "BUY":
        raw = ((100, 112, 98, 110), (110, 122, 108, 120), (120, 132, 118, 130))
    else:
        raw = ((130, 132, 118, 120), (120, 122, 108, 110), (110, 112, 98, 100))
    return tuple(MappingProxyType({"open": o, "high": h, "low": l, "close": c}) for o, h, l, c in raw)


def _vote(verdict="PASS", reason="OK", finished_ms=AT + 500, **extra):
    return MappingProxyType({"verdict": verdict, "reason": reason, "finished_ms": finished_ms, **extra})


def _rev(side="BUY", spread=10, m15=20, m60=40, bars=None, **kw):
    facts = MappingProxyType({"side": side, "close_ms": T0, "spread": spread, "low": 95, "high": 135, "stop_points": 100, "target_points": 300, "bars": _bars(side) if bars is None else bars})
    base = {"at": AT, "facts": facts, "context": MappingProxyType({"changes": MappingProxyType({"move_15m": m15, "move_60m": m60}), "finished_ms": AT + 200})}
    base.update(kw)
    return MappingProxyType(base)


def _chk(res, verdict, reason=None):
    assert res["verdict"] == verdict and res["finished_ms"] == NOW and res["latency_ms"] == 0
    assert re.fullmatch(r"[A-Z][A-Z0-9_]*", res["reason"]) and 0 < len(res["detail"]) < 220
    if reason:
        assert res["reason"] == reason


def test_arm_g_debate_and_waiting():
    _chk(decide("G", _rev("BUY", gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "DEBATE_PASS")
    r_sell = decide("G", _rev("SELL", m15=-20, m60=-40, gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS)
    _chk(r_sell, "PASS", "DEBATE_PASS")
    assert "bull(" in r_sell["detail"] and "bear(" in r_sell["detail"]
    _chk(decide("G", _rev("BUY", gemma=_vote(), bonsai=_vote("SKIP")), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "DEBATE_LLM_SPLIT")
    _chk(decide("G", _rev("BUY", m15=-15, m60=-30, bars=_bars("SELL"), gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "DEBATE_COUNTEREVIDENCE")
    assert decide("G", _rev("BUY", gemma=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS) is None


def test_arm_h_and_i_independent():
    _chk(decide("H", _rev(quant=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "QUANT_PASS")
    _chk(decide("H", _rev(quant=_vote("SKIP")), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "QUANT_SKIP")
    assert decide("H", _rev(), now_ms=NOW, risk=RISK, weights=WEIGHTS) is None
    _chk(decide("I", _rev(ml=_vote(), gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "ML_LLM_PASS")
    _chk(decide("I", _rev(ml=_vote("SKIP"), gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "ML_LLM_SKIP")
    assert decide("I", _rev(ml=_vote(), gemma=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS) is None


@pytest.mark.parametrize("risk_ov,spread,reason", [
    ({"open": 1, "pending": 0, "gross_risk_bps": 149, "unpriced": False}, 25, "RISK_PASS"),
    ({"open": 1, "pending": 1, "gross_risk_bps": 50, "unpriced": False}, 10, "RISK_MAX_HOLDS"),
    ({"open": 0, "pending": 0, "gross_risk_bps": 150, "unpriced": False}, 10, "RISK_GROSS_LIMIT"),
    ({"open": 0, "pending": 0, "gross_risk_bps": 50, "unpriced": True}, 10, "RISK_UNPRICED"),
    ({"open": 0, "pending": 0, "gross_risk_bps": 50, "unpriced": False}, 26, "RISK_COST_HIGH"),
])
def test_arm_j_risk_veto(risk_ov, spread, reason):
    _chk(decide("J", _rev(spread=spread), now_ms=NOW, risk=risk_ov, weights=WEIGHTS), "PASS" if reason == "RISK_PASS" else "SKIP", reason)


def test_arm_k_regime_routing():
    _chk(decide("K", _rev("BUY", m15=20, m60=40, ml=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "REGIME_TREND_PASS")
    _chk(decide("K", _rev("SELL", m15=-20, m60=-40, ml=_vote("SKIP")), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "REGIME_TREND_SKIP")
    _chk(decide("K", _rev("BUY", m15=15, m60=-40, quant=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "REGIME_REVERSAL_PASS")
    assert decide("K", _rev("BUY", m15=15, m60=-40), now_ms=NOW, risk=RISK, weights=WEIGHTS) is None
    _chk(decide("K", _rev("BUY", m15=0, m60=40), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "REGIME_UNCERTAIN")


def test_arm_l_weighted_ensemble_and_error_distinction():
    all_ok = _rev(ml=_vote(), gemma=_vote(), bonsai=_vote("SKIP"), quant=_vote())
    _chk(decide("L", all_ok, now_ms=NOW, risk=RISK, weights=WEIGHTS), "PASS", "ENSEMBLE_PASS")
    heavy = {"ml": 0.8, "gemma": 0.05, "bonsai": 0.05, "quant": 0.1}
    one_yes = _rev(ml=_vote(), gemma=_vote("SKIP"), bonsai=_vote("SKIP"), quant=_vote("SKIP"))
    _chk(decide("L", one_yes, now_ms=NOW, risk=RISK, weights=heavy), "SKIP", "ENSEMBLE_QUORUM_FAIL")
    neg = _rev(ml=_vote("SKIP"), gemma=_vote("SKIP"), bonsai=_vote("PASS"), quant=_vote("SKIP"))
    _chk(decide("L", neg, now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "ENSEMBLE_MAJORITY_SKIP")
    err = _rev(ml=_vote(error="timeout"), gemma=_vote(), bonsai=_vote(), quant=_vote())
    _chk(decide("L", err, now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "ENSEMBLE_VOTE_ERROR")
    assert decide("L", _rev(ml=_vote(), gemma=_vote(), bonsai=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS) is None


def test_causal_time_and_invalid_inputs():
    assert decide("H", _rev(), now_ms=T0 + 59_999, risk=RISK, weights=WEIGHTS) is None
    assert decide("H", _rev(), now_ms=T0 + 60_000, risk=RISK, weights=WEIGHTS)["reason"] == "EXPIRED"
    _chk(decide("H", _rev(quant=_vote(finished_ms=NOW + 1)), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "INVALID_VOTE")
    _chk(decide("H", _rev(quant=_vote(finished_ms=AT - 1)), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "INVALID_VOTE")
    _chk(decide("H", _rev(at=T0 - 1, quant=_vote()), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "CAUSAL_VIOLATION")
    _chk(decide("H", _rev(quant=_vote("MAYBE")), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "INVALID_VOTE")
    assert decide("H", _rev(quant=_vote()), now_ms=True, risk=RISK, weights=WEIGHTS)["reason"] == "INVALID_TIME"
    _chk(decide("Z", _rev(), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "UNKNOWN_ARM")
    _chk(decide("J", _rev(spread=True), now_ms=NOW, risk=RISK, weights=WEIGHTS), "SKIP", "INVALID_INPUT")
    _chk(decide("J", _rev(), now_ms=NOW, risk={**RISK, "open": False}, weights=WEIGHTS), "SKIP", "INVALID_INPUT")
    _chk(decide("J", _rev(), now_ms=NOW, risk=RISK, weights={**WEIGHTS, "ml": float("nan")}), "SKIP", "INVALID_INPUT")
    _chk(decide("J", _rev(), now_ms=NOW, risk=RISK, weights={**WEIGHTS, "ml": 0.0}), "SKIP", "INVALID_INPUT")
