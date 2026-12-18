from copy import deepcopy
from datetime import timedelta

import numpy as np
import pytest

from research_backend.app.midnight_market import stamp
from research_backend.app.midnight_rejection_learning import level_path, shadow, learn, outcome
from research_backend.app.midnight_normalized import NormalizedMinutes
from research_backend.app.midnight_continuation import Observation
from research_backend.app.midnight_rejection_learning import touch_forecasts
from research_backend.app.strategy_midnight import rules_for
from research_backend.tests.test_midnight_adaptive import DAY, DECISION, example
from research_backend.tests.test_midnight_reference import CAL
from scripts import midnight_rejection_audit as audit

RULES = rules_for("adaptive")
NOW = DECISION * 1000


def rejected():
    c = example()
    c["events"][-1] = dict(state="rejected", at=DECISION, reason="NO_DISPLACEMENT")
    c["gates"]["displacement"] = "NO_DISPLACEMENT"
    c["decision_quote"]["ms"] = NOW
    return c


def test_short_bid_entry_ask_exit_and_exclusive_close():
    p = dict(entry=100, stop=110, target=80)
    q = np.array([[1, 99, 101], [2, 100, 101], [3, 79, 81], [4, 109, 110]])
    assert level_path(q, "short", p, 1, 4)["first_level"] is None
    result = level_path(q, "short", p, 1, 5)
    assert (result["touch_ms"], result["level_ms"], result["first_level"]) == (2, 4, "STOP")
    assert level_path(q, "short", p, 1, 2)["miss_points"] == 1


def test_long_ask_entry_bid_exit_preserves_equal_ms_tick_order():
    q = np.array([[1, 120, 121], [1, 98, 100], [2, 119, 121], [3, 120, 122]])
    p = dict(entry=100, stop=90, target=120)
    result = level_path(q, "long", p, 1, 4)
    assert (result["first_level"], result["level_ms"]) == ("TARGET", 3)


def test_late_touch_is_never_a_fill_or_a_loss():
    c = rejected()
    before = deepcopy(c)
    p = c["plan"]
    entry = p["entry"]
    q = np.array([[NOW+5001, entry, entry], [NOW+6000, p["stop"], p["stop"]]])
    result = shadow(c, q, {}, stamp(DAY, 5), RULES, CAL)
    assert result["reason"] == "STALE_QUOTE" and result["ms"] == NOW+5001
    assert result["state"] == "unfilled" and result["net_r"] is None
    assert outcome(result, dict(touch_ms=NOW+5002, first_level="TARGET")) == "TOUCH_AFTER_CANCEL"
    assert outcome(result, dict(touch_ms=None, miss_points=8)) == "UNTOUCHED"
    assert c == before


@pytest.mark.parametrize("end,expected", [("stop", -1), ("target", 2)])
def test_shadow_exits_are_distinct_from_unfilled_orders(end, expected):
    c = rejected()
    p = c["plan"]
    q = np.array([[NOW+5000, p["entry"], p["entry"]], [NOW+6000, p[end], p[end]]])
    result = shadow(c, q, {}, stamp(DAY, 5), RULES, CAL)
    assert result["filled_ms"] == NOW+5000 and result["net_r"] == expected
    assert c["events"][-1]["state"] == "rejected"


def test_missing_target_excess_risk_and_unknown_calendar_are_excluded():
    c = rejected()
    assert shadow(c, None, {}, stamp(DAY, 5), RULES, None) is None
    c["plan"]["size"]["risk_usd"] += 1
    assert shadow(c, None, {}, stamp(DAY, 5), RULES, CAL) is None
    c = rejected()
    del c["plan"]["target"]
    assert shadow(c, None, {}, stamp(DAY, 5), RULES, CAL) is None


@pytest.mark.parametrize("change", ["missing", "stale", "future", "spread", "other_reason"])
def test_shadow_checks_original_quote_and_rejection_independently(change):
    c = rejected()
    quote = c["decision_quote"]
    if change == "missing":
        c["decision_quote"] = None
    elif change == "stale":
        quote["ms"] = NOW - RULES["variants"]["adaptive"]["quote_max_age_ms"] - 1
    elif change == "future":
        quote["ms"] = NOW + 1
    elif change == "spread":
        quote["ask"] += 100
    else:
        c["events"][-1]["reason"] = "NEWS_BLACKOUT"
    price = c["plan"]["entry"]
    q = np.array([[NOW + 1, price, price]])
    assert shadow(c, q, {}, stamp(DAY, 5), RULES, CAL) is None


@pytest.mark.parametrize("gate", ["calendar", "spread", "plan", "invalidation", "learning",
                                  "bias", "volume", "displacement"])
def test_other_veto_cannot_be_bypassed(gate):
    c = rejected()
    c["gates"][gate] = "BLOCK"
    assert shadow(c, None, {}, stamp(DAY, 5), RULES, CAL) is None


def sample(i, hit=False):
    day = DAY + timedelta(days=i)
    return dict(day=str(day), case=str(i), broker="a", symbol="GBPUSD", decision=stamp(day, 3),
                resolved=stamp(day, 4), coords=[0.2]*9, touch=hit, continuation=True if hit else None,
                baseline=dict(touch=0.3, continuation=0.5), liquidity=0.05)


def test_forecast_is_day_blocked_broker_specific_and_censored():
    rows = [sample(i, i % 2 == 1) for i in range(30)]
    key = rows[-1]
    other = [dict(key, case="second", touch=True, continuation=False),
             dict(key, broker="b"), dict(key, symbol="AUDUSD")]
    forecasts, _ = learn(rows + other)
    assert forecasts[-3]["touch"] == forecasts[-4]["touch"]
    assert forecasts[-3]["continuation"]["days"] == 14
    assert forecasts[-1]["touch"]["days"] == forecasts[-2]["touch"]["days"] == 0
    assert forecasts[-4] == learn(rows)[0][-1]
    with pytest.raises(ValueError):
        learn(rows + [key])
    with pytest.raises(ValueError):
        learn([dict(key, resolved=stamp(DAY+timedelta(days=30)))])


def test_ambiguous_session_keys_cannot_reorder_forecasts():
    rows = [sample(i) for i in range(22)]
    bad = dict(rows[0], day=rows[0]["day"].replace("-", ""))
    with pytest.raises(ValueError):
        learn([bad, *rows[1:]])
    population = [Observation(**{k: r[k] for k in Observation.__dataclass_fields__}) for r in rows]
    with pytest.raises(ValueError):
        touch_forecasts(population, [bad])
    with pytest.raises(ValueError):
        touch_forecasts(population + [population[-1]], [sample(23)])


def test_sparse_forecasts_abstain_and_daily_training_is_order_independent():
    rows = [sample(i, i % 2 == 1) for i in range(50)]
    rows.append(dict(rows[0], case="same day"))
    result, metrics = learn(rows)
    assert result[19]["touch"]["probability"] is None
    assert result[20]["touch"]["days"] == 20
    assert metrics[0]["scored_days"] == 30
    assert learn(list(reversed(rows))) == (list(reversed(result)), metrics)


def test_calibration_is_partial_and_reverts_when_unhelpful():
    rows = [sample(i) for i in range(45)]
    result, metrics = learn(rows)
    assert not result[20]["touch"]["calibrated"]
    assert 0.05 < result[21]["touch"]["probability"] < 0.3
    assert 0 < result[-1]["touch"]["weight"] < 1
    assert metrics[0]["brier"]["adaptive"] < metrics[0]["brier"]["existing"]
    for row in rows:
        row["baseline"]["touch"] = 0
    assert not learn(rows)[0][-1]["touch"]["calibrated"]


def test_overprediction_control_is_downward_only_and_day_blocked():
    rows = [dict(sample(i), liquidity=0.9, touch_ceiling=0.25) for i in range(60)]
    predictions, _ = learn(rows)
    assert predictions[20]["touch"]["probability"] == 0.25
    assert 0.25 / 2 <= predictions[-1]["touch"]["probability"] < 0.25
    alternate = dict(rows[-1], touch=True, continuation=True, case="another")
    assert learn(rows + [alternate])[0][-1]["touch"] == predictions[-1]["touch"]
    positive = [dict(r, touch=True, continuation=True) for r in rows]
    assert learn(positive)[0][-1]["touch"]["probability"] == 0.25


def test_price_distance_quote_model_uses_only_prior_days():
    def training_day(i):
        r = sample(i, i % 2 == 0)
        coords = [0.2]*9
        coords[-1] = 0.01 if r["touch"] else 0.8
        return Observation(r["day"], r["decision"], r["resolved"], coords,
                           r["touch"], r["continuation"])

    population = [training_day(i) for i in range(40)]
    near = sample(40)
    far = sample(40)
    far["coords"][4] = 0.9  # Same fraction of risk, more points to the limit.
    pred = touch_forecasts(population, [near, far])
    assert pred[0] > pred[1]
    assert pred == touch_forecasts(population + [training_day(40), training_day(41)], [near, far])
    assert touch_forecasts(population[:19], [near]) == [None]


def test_sparse_continuation_keeps_existing_score_and_validation_is_separate():
    rows = [dict(sample(i, True), liquidity=0.95) for i in range(60)]
    result, metrics = learn(rows, validation_start=rows[45]["day"])
    assert all(r["continuation"]["probability"] == 0.5 for r in result[20:])
    assert metrics[0]["validation"]["scored_days"] == 15
    assert metrics[0]["development"]["scored_days"] == 25
    assert metrics[0]["validation"]["brier"]["adaptive"] < metrics[0]["validation"]["brier"]["existing"]
    assert metrics[0]["validation"]["per_setup"]["hits"] == 15
    assert metrics[0]["validation"]["within_two_points"]["count"] == 0
    assert result == learn(rows, validation_start=rows[10]["day"])[0]


def test_fallback_and_duplicate_day_weighting():
    rows = [sample(i) for i in range(42)]
    rows[-1]["liquidity"] = None
    result, metrics = learn(rows)
    assert result[-1]["touch"]["probability"] == rows[-1]["baseline"]["touch"]
    duplicate = dict(rows[25], case="second")
    extended, scores = learn(rows + [duplicate])
    assert extended[:-1] == result
    assert scores[0]["scored_days"] == metrics[0]["scored_days"]
    assert scores[0]["brier"] == metrics[0]["brier"]
    assert scores[0]["per_setup"]["count"] == metrics[0]["per_setup"]["count"] + 1
    assert scores[0]["multiple_setup_days"]["days"] == 1
    assert scores[0]["single_setup_days"]["days"] == 21
    assert scores[0]["per_setup"]["brier"]["adaptive"] != metrics[0]["per_setup"]["brier"]["adaptive"]


def test_prefix_scan_hides_future_ticks_and_incomplete_minutes(monkeypatch):
    seen = []

    def check(symbol, day, minutes, quotes, previous, cfg, rules, variant, cutoff, cal):
        assert max(minutes) + 60 == cutoff
        assert quotes[-1, 0] == cutoff * 1000
        seen.append(cutoff)
        return [], {}

    monkeypatch.setattr(audit, "detect", check)
    monkeypatch.setattr(audit, "additional", lambda *args: [])
    monkeypatch.setattr(audit, "candidates", lambda *args: [])
    ts = range(stamp(DAY), stamp(DAY, 5) + 60, 60)
    q = np.array([[t * 1000, 10, 11] for t in ts])
    m = NormalizedMinutes(dict.fromkeys(ts), {}, None)
    assert audit.scan("GBPUSD", DAY, q, m, None, RULES, CAL) == ({}, 60, 0)
    assert seen == list(range(stamp(DAY, 2), stamp(DAY, 5), 180))
