"""No stores, clients or real clocks. Supply only accepted reservation and final-close facts."""
from datetime import datetime
import json

from pydantic import ValidationError
import pytest

from research_backend.app import paper_goals as goals
from research_backend.app.paper_budget import Blocked

FX = dict(identity="a"*64, venue="FX", symbol="EURUSD", isin=None)
PEER = dict(identity="b"*64, venue="FX", symbol="GBPUSD", isin=None)
NSE = dict(identity="c"*64, venue="NSE", symbol="SYNTH", isin="IN1234567890")
BSE = dict(identity="d"*64, venue="BSE", symbol="OTHER", isin=NSE["isin"])


def ms(iso):
    return int(datetime.fromisoformat(iso+"+00:00").timestamp()*1000)


NOW = ms("2026-02-03T05:00")
DAY = 86_400_000


@pytest.mark.parametrize("boundary,old,new", [
    ("2026-02-03T22:00", "2026-02-02", "2026-02-03"),
    ("2026-05-05T21:00", "2026-05-04", "2026-05-05"),
    ("2026-03-08T21:00", "2026-03-05", "2026-03-08"),
    ("2026-11-01T22:00", "2026-10-29", "2026-11-01"),
])
def test_new_york_boundary_across_seasons_and_weekends(boundary, old, new):
    stamp = ms(boundary)
    assert goals.session_id(FX, stamp-1) == "FX:"+old
    assert goals.session_id(FX, stamp) == "FX:"+new


def test_utc_day_change_calendar_revision_and_label_changes_never_reset_a_goal():
    at = ms("2026-02-03T23:59")
    state, policy = {}, goals.Policy()
    goals.reserve(state, policy, FX, at, "r")
    goals.close(state, policy, FX, at+1, "r", 1, "TIME")
    changed = dict(FX, calendar=dict(session_id="new"), mapping_version="changed")
    assert goals.reason(state, policy, changed, at+60000) == "WIN_TARGET_REACHED"
    assert goals.reason(state, policy, PEER, at+60000) is None
    midnight = ms("2026-02-03T18:30")
    assert goals.session_id(NSE, midnight-1) == "NSE:2026-02-03"
    assert goals.session_id(BSE, midnight) == "BSE:2026-02-04"


@pytest.mark.parametrize("item", [FX, NSE, BSE])
def test_loss_reduction_final_win_duplicate_suppression_restart_and_next_session(item):
    state, policy = {}, goals.Policy()
    assert goals.reserve(state, policy, item, NOW, "loss")
    assert not goals.reserve(state, policy, item, NOW, "loss")
    assert goals.close(state, policy, item, NOW+5, "loss", -400, "STOP")
    assert goals.reason(state, policy, item, NOW+60004) == "RETRY_COOLDOWN"
    assert goals.summary(state, policy, item, NOW+60004)["retry_after_ms"] == 1
    assert goals.reserve(state, policy, item, NOW+60005, "win")
    # A partial remains on the same reservation until the ledger returns CLOSED.
    with pytest.raises(Blocked, match="INVALID_EXIT_TRIGGER"):
        goals.close(state, policy, item, NOW+60006, "win", 250, "REDUCED")
    pending = goals.summary(state, policy, item, NOW+60006)
    assert (pending["attempts"], pending["active"], pending["wins"], pending["net"]) == (2, True, 0, -400)
    assert goals.close(state, policy, item, NOW+60007, "win", 150, "TIME")
    restored = json.loads(json.dumps(state, sort_keys=True))
    assert not goals.close(restored, policy, item, NOW+60008, "win", 150, "TIME")
    with pytest.raises(Blocked, match="WIN_TARGET_REACHED"):
        goals.reserve(restored, policy, item, NOW+180000, "blocked")
    assert restored == state
    result = goals.summary(restored, policy, item, NOW+180000)
    assert (result["attempts"], result["wins"], result["net"]) == (2, 1, -250)
    assert (result["targets"], result["time_wins"]) == (0, 1)
    assert (result["win_target"], result["max_attempts"]) == (1, 3)
    new_day = goals.summary(restored, policy, item, NOW+DAY)
    assert new_day["reason"] is None and new_day["session_id"] != result["session_id"]
    assert new_day["net"] == new_day["wins"] == new_day["attempts"] == 0
    assert restored == state  # read-only projections
    assert goals.reserve(restored, policy, item, NOW+DAY, "next")
    assert set(restored[item["identity"]]["reservations"]) == {"next"}


def test_attempt_limit_and_cancellation_do_not_create_profits():
    state, policy = {}, goals.Policy(retry_ms=10)
    goals.reserve(state, policy, FX, NOW, "a")
    assert goals.cancel(state, policy, FX, NOW+1, "a")
    assert not goals.cancel(state, policy, FX, NOW+3, "a")
    assert goals.reason(state, policy, FX, NOW+10) == "RETRY_COOLDOWN"
    goals.reserve(state, policy, FX, NOW+11, "b")
    goals.close(state, policy, FX, NOW+12, "b", 0, "TARGET")
    goals.reserve(state, policy, FX, NOW+22, "c")
    goals.close(state, policy, FX, NOW+23, "c", -1, "TARGET")
    result = goals.summary(state, policy, FX, NOW+24)
    assert result["attempts"] == 3 and result["reason"] == "ATTEMPT_LIMIT"
    assert result["wins"] == 0 and result["targets"] == 2 and result["net"] == -1


def test_fx_attempt_reset_keeps_history_cooldown_and_session_losses():
    state, policy = {}, goals.Policy(max_attempts=1, retry_ms=10, loss_limit=100)
    goals.reserve(state, policy, FX, NOW, "loss")
    with pytest.raises(Blocked, match="ATTEMPT_RESET_UNAVAILABLE"):
        goals.reset_fx_attempts(state, policy, FX, NOW)
    goals.close(state, policy, FX, NOW+1, "loss", -40, "STOP")
    goals.reset_fx_attempts(state, policy, FX, NOW+2)
    restored = json.loads(json.dumps(state))
    current = goals.summary(restored, policy, FX, NOW+2)
    assert (current["attempts"], current["net"], current["reason"]) == (0, -40, "RETRY_COOLDOWN")
    assert not goals.reserve(restored, policy, FX, NOW+11, "loss")
    assert goals.reserve(restored, policy, FX, NOW+11, "next")
    goals.close(restored, policy, FX, NOW+12, "next", -60, "STOP")
    assert goals.reason(restored, policy, FX, NOW+12) == "LOSS_LIMIT"
    with pytest.raises(Blocked, match="ATTEMPT_RESET_UNAVAILABLE"):
        goals.reset_fx_attempts(restored, policy, FX, NOW+12)
    assert goals.reserve(restored, policy, FX, NOW+DAY, "tomorrow")
    assert goals.summary(restored, policy, FX, NOW+DAY)["attempts"] == 1


def test_fx_attempt_reset_restores_only_one_budget():
    state, policy = {}, goals.Policy(retry_ms=0)
    for item in (FX, PEER, NSE):
        for n in range(3):
            key = item["symbol"]+str(n)
            goals.reserve(state, policy, item, NOW, key)
            goals.cancel(state, policy, item, NOW, key)
    goals.reset_fx_attempts(state, policy, FX, NOW)
    assert goals.reason(state, policy, PEER, NOW) == "ATTEMPT_LIMIT"
    for item in (NSE, FX):
        with pytest.raises(Blocked, match="ATTEMPT_RESET_UNAVAILABLE"):
            goals.reset_fx_attempts(state, policy, item, NOW)
    for n in range(3):
        goals.reserve(state, policy, FX, NOW, str(n))
        goals.cancel(state, policy, FX, NOW, str(n))
    assert goals.reason(state, policy, FX, NOW) == "ATTEMPT_LIMIT"
    assert len(state[FX["identity"]]["reservations"]) == 6


def test_identity_overrides_inherit_unspecified_fields_and_lock_native_loss_at_equality():
    state = {}
    policy = goals.Policy(retry_ms=0, loss_limit=100, overrides={
        FX["identity"]: dict(win_target=2, loss_limit=150), PEER["identity"]: dict(max_attempts=1)})
    policy = goals.Policy.model_validate_json(policy.model_dump_json())
    goals.reserve(state, policy, FX, NOW, "r")
    goals.close(state, policy, FX, NOW+1, "r", -149, "STOP")
    assert goals.reason(state, policy, FX, NOW+1) is None
    goals.reserve(state, policy, FX, NOW+1, "s")
    goals.close(state, policy, FX, NOW+2, "s", -1, "STOP")
    assert goals.reason(state, policy, FX, NOW+2) == "LOSS_LIMIT"
    peer = goals.summary(state, policy, PEER, NOW+2)
    assert peer["max_attempts"] == 1 and peer["loss_limit"] == 100 and peer["reason"] is None


def test_alternate_listing_cannot_bypass_busy_cooldown_or_cumulative_win_goal():
    state, policy = {}, goals.Policy(win_target=2, retry_ms=100)
    goals.reserve(state, policy, NSE, NOW, "n")
    assert goals.reason(state, policy, BSE, NOW) == "ISSUER_LOCK"
    goals.close(state, policy, NSE, NOW+1, "n", 100, "TARGET")
    assert goals.summary(state, policy, BSE, NOW+100)["issuer_reason"] == "RETRY_COOLDOWN"
    goals.reserve(state, policy, BSE, NOW+101, "b")
    goals.close(state, policy, BSE, NOW+102, "b", 150, "TIME")
    for item in (NSE, BSE):
        local = goals.summary(state, policy, item, NOW+300)
        assert local["wins"] == 1 and local["attempts"] == 1
        assert local["reason"] == "ISSUER_LOCK" and local["issuer_reason"] == "WIN_TARGET_REACHED"
        assert goals.reason(state, goals.Policy(issuer_lock=False, win_target=2, retry_ms=0), item, NOW+300) is None
        assert goals.reason(state, policy, item, NOW+DAY) is None


@pytest.mark.parametrize("policy,net,expected", [
    (goals.Policy(loss_limit=200), -200, "LOSS_LIMIT"),
    (goals.Policy(max_attempts=1), 0, "ATTEMPT_LIMIT"),
    (goals.Policy(overrides={BSE["identity"]: dict(win_target=2)}), 5, "WIN_TARGET_REACHED"),
])
def test_listing_switch_preserves_stricter_limits(policy, net, expected):
    state = {}
    goals.reserve(state, policy, NSE, NOW, "n")
    goals.close(state, policy, NSE, NOW+1, "n", net, "FLATTEN")
    result = goals.summary(state, policy, BSE, NOW+60001)
    assert result["reason"] == "ISSUER_LOCK" and result["issuer_reason"] == expected


def test_unresolved_prior_hold_stays_with_its_origin_and_reconciliation_precedes_reset():
    state, policy = {}, goals.Policy()
    goals.reserve(state, policy, NSE, NOW, "late")
    goals.reserve(state, policy, FX, NOW+DAY, "other")
    held = goals.summary(state, policy, NSE, NOW+DAY)
    assert held["session_id"] == goals.session_id(NSE, NOW) and held["reason"] == "INSTRUMENT_BUSY"
    assert goals.reason(state, policy, BSE, NOW+DAY) == "ISSUER_LOCK"
    goals.close(state, policy, NSE, NOW+DAY, "late", 100, "UNRESOLVED")
    assert state[NSE["identity"]]["session_id"] == held["session_id"]
    assert goals.summary(state, policy, NSE, NOW+DAY)["wins"] == 0
    assert goals.reason(state, policy, BSE, NOW+DAY) is None


def test_conflicting_replays_and_unknown_reservations_are_rejected_without_mutating():
    state, policy = {}, goals.Policy()
    goals.reserve(state, policy, FX, NOW, "r")
    with pytest.raises(Blocked, match="GOAL_CONFLICT"):
        goals.reserve(state, policy, PEER, NOW, "r")
    with pytest.raises(Blocked, match="INSTRUMENT_BUSY"):
        goals.reserve(state, policy, FX, NOW, "other")
    with pytest.raises(Blocked, match="UNKNOWN_RESERVATION"):
        goals.cancel(state, policy, PEER, NOW, "r")
    with pytest.raises(Blocked, match="CLOCK_REVERSED"):
        goals.close(state, policy, FX, NOW-1, "r", 1, "TIME")
    with pytest.raises(Blocked, match="INVALID_EPISODE_NET"):
        goals.close(state, policy, FX, NOW+1, "r", True, "TIME")
    goals.close(state, policy, FX, NOW+1, "r", 3, "TIME")
    saved = json.dumps(state)
    with pytest.raises(Blocked, match="GOAL_CONFLICT"):
        goals.cancel(state, policy, FX, NOW+2, "r")
    with pytest.raises(Blocked, match="GOAL_CONFLICT"):
        goals.close(state, policy, FX, NOW+2, "r", 4, "TIME")
    assert goals.reason(state, policy, FX, NOW) == "CLOCK_REVERSED"
    assert saved == json.dumps(state)


@pytest.mark.parametrize("invalid", [
    dict(win_target=0), dict(win_target=4), dict(retry_ms=-1), dict(max_attempts=101),
    dict(loss_limit=0), dict(issuer_lock=1), dict(overrides={"EURUSD": dict(win_target=1)}),
    dict(overrides={FX["identity"]: dict(max_attempts=False)}),
    dict(overrides={FX["identity"]: dict(win_target=3, max_attempts=2)}),
])
def test_policy_rejects_invalid_or_unachievable_limits(invalid):
    with pytest.raises(ValidationError):
        goals.Policy(**invalid)
