"""External target selection and risk invariants, using synthetic bars only."""
from datetime import date, timedelta

import pytest

from research_backend.app.midnight_external import external_targets
from research_backend.app.midnight_market import Bar, stamp
from research_backend.app.midnight_policy import plan
from research_backend.app.strategy_midnight import rules_for, source_inputs

DAY = date(2026, 12, 14)  # Monday
OPEN = stamp(DAY - timedelta(days=1), 17)
SPLIT = stamp(DAY - timedelta(days=1), 21)
MID = stamp(DAY)
AT = stamp(DAY, 3)
PREVIOUS = Bar(stamp(DAY-timedelta(days=4), 17), 1000, 1500, 500, 1010, 2000)
CFG = rules_for("external")["variants"]["external"]


def history():
    return {t: Bar(t, 1000, 1000 + span, 1000 - span, 1000, 1)
            for t in range(OPEN+300, AT+60, 60)
            for span in [300 if t < SPLIT else 120 if t < MID else 20]}


@pytest.mark.parametrize("side,sign,edge", [("long",1,"high"),("short",-1,"low")])
def test_nearest_level_cannot_be_skipped_to_clear_minimum_reward(side, sign, edge):
    candles = history()
    candles[AT] = Bar(AT, 1000, 8888, 1, 1000, 3000)  # still open at decision
    levels, evidence = external_targets(DAY, candles, PREVIOUS, AT, side, 1000, None)
    assert len(levels) == 3
    assert evidence[0]["known"] == stamp(date(2026, 12, 11), 17)
    result, reason = plan(side, 1000, 1000-sign*95, levels, CFG, 2)
    assert result["target_source"] == f"h4_21_01_{edge}"
    assert result["planned_R"] == 1.2 and reason == "INSUFFICIENT_REWARD"
    levels, evidence = external_targets(DAY, candles, PREVIOUS, AT, side, 1000,
                                        dict(ms=AT*1000, bid=1000+sign*120))
    assert evidence[-1]["status"] == "TOUCHED_OR_INTERNAL"
    result, reason = plan(side, 1000, 1000-sign*95, levels, CFG, 2)
    assert result["target_source"] == f"h4_17_21_{edge}" and reason == "PASS"
    assert result["size"]["risk_usd"] <= 50


def test_past_touch_incomplete_history_and_no_internal_fallback():
    candles = history()
    candles[SPLIT] = Bar(SPLIT,1000,1510,950,1000,4)
    levels, evidence = external_targets(DAY,candles,PREVIOUS,AT,"long",1000,None)
    assert "d1_previous_high" not in levels and "h4_17_21_high" not in levels
    assert evidence[0]["status"] == "TOUCHED_OR_INTERNAL"
    del candles[MID-60]
    levels, evidence = external_targets(DAY,candles,PREVIOUS,AT,"long",1000,None)
    assert levels == {} and all(r["status"] == "MISSING_HISTORY" for r in evidence)
    assert plan("long",1000,950,levels,CFG,2)[1] == "NO_TARGET"


def test_external_only_changes_targets():
    old = rules_for("sequential")["variants"]["sequential"]
    assert {k for k in old if old[k] != CFG[k]} == {"name", "target"}
    assert CFG["minimum_R"] == 1.5 and CFG["risk_fraction"] == 0.005
    assert plan("long",1000,790,{"high":1800},CFG,2)[1] == "STOP_TOO_FAR"
    assert plan("long",1000,955,{"high":1200},CFG,13)[1] == "SPREAD_RISK"
    with pytest.raises(ValueError):
        source_inputs("archived",source_inputs("archived",variant="sequential")[1],"external")


def test_template_pinning_and_replay_compatibility(client):
    base = "/api/strategies/v1"
    options = {row["id"]:row["definition"] for row in client.get(base+"/templates").json()}
    v3 = options["midnight-external-v3"]
    assert v3["variant"] == "external"
    assert v3["effective_configuration"]["variant_settings"] == CFG
    v2 = options["midnight-sequential-v2"]
    assert v2["input_pin"]["id"] != v3["input_pin"]["id"]
    assert not client.post(base+"/validate",json=v3|{"input_pin":v2["input_pin"]}).json()["valid"]
    assert any(x["id"]==v3["input_pin"]["id"] and x["variant"]=="external"
               for x in client.get("/api/midnight/runs").json())
