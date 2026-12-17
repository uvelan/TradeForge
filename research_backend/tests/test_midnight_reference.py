from datetime import date

import numpy as np
import pytest
from fastapi import HTTPException

from research_backend.app.midnight_detector import detect
from research_backend.app.midnight_market import Bar, stamp
from research_backend.app.midnight_normalized import NormalizedMinutes
from research_backend.app.midnight_routes import Action, freeze
from research_backend.app.strategy_midnight import rules_for

RULES = rules_for("reference")
CFG = RULES["variants"]["reference"]
DAY = date(2024, 1, 9)
START = stamp(DAY)
DECISION = START+48*180
CAL = dict(coverage=[dict(currency=ccy, published=0, start=0, end=2**32)
                     for ccy in ("AUD", "USD")], events=[])


def run(at=DECISION, *, shift=0, remove=None, spread=3, volume=1, calendar=CAL, breach=False, evening=True, late_spread=None, variant="reference"):
    # Independent synthetic prices on a different date, with a bearish M15
    # imbalance across quarters 1-3. The final M3 imbalance needs all three bars.
    rows = {}
    if evening:
        for t in range(START-7*3600,START,60):
            rows[t]=Bar(t,20100+shift,20120+shift,20080+shift,20110+shift,2)
    for i in range(48):
        price = 20100 if i < 10 else 20065 if i < 15 else 20040 if i < 20 else 20020
        o,h,l,c = {
            43:(20022,20039,20018,20036),
            44:(20036,20054,20033,20049),
            45:(20049,20081,20048,20072),
            46:(20072,20085 if breach else 20074,20010,20012),
            47:(20012,20030,20008,20026),
        }.get(i,(price,price+3,price-3,price+1))
        for j in range(3):
            t=START+i*180+j*60
            rows[t]=Bar(t,o+shift,h+shift,l+shift,c+shift,20 if i==46 else 3)
    if remove is not None:
        del rows[remove]
    minutes=NormalizedMinutes(rows,{},lambda t,cfg:(20,volume))
    ticks=np.array([[t*1000,20020+shift,20020+shift+spread] for t in range(START,at+1,60)])
    if late_spread is not None:
        ticks[-1,2] = ticks[-1,1]+late_spread
    previous=Bar(START-2*86400,20100+shift,20300+shift,19700+shift,20100+shift,500)
    rules = rules_for(variant)
    return detect("AUDUSD", DAY, minutes, ticks, previous, rules["variants"][variant], rules, variant, at, calendar)


def test_causal_and_price_invariant():
    assert not run(DECISION-1)[0]
    for shift in [0,10000]:
        cases, _ = run(shift=shift)
        case, = cases
        assert case["decision"] == DECISION
        assert case["events"][-1]["state"] == "qualified"
        assert case["plan"]["entry"] == 20030+shift
        assert case["plan"]["stop"] == 20086+shift
        assert case["plan"]["planned_R"] == 2
        assert case["plan"]["size"]["risk_usd"] <= 50
    cases, coverage = run(remove=DECISION-60)
    assert not cases and coverage["first_missing"] == DECISION-180


@pytest.mark.parametrize("changes,reason", [
    ({"evening":False},"NO_TARGET"),
    ({"calendar":None},"UNKNOWN_CALENDAR"),
    ({"spread":20},"STALE_OR_WIDE_QUOTE"),
    ({"volume":60},"VOLUME_NOT_ABOVE_SLOT_MEDIAN"),
    ({"breach":True},"ARM_EXTREME_BREACHED"),
])
def test_pattern_is_not_permission(changes, reason):
    case, = run(**changes)[0]
    assert case["events"][-2]["state"] == "pattern"
    assert case["events"][-1] == dict(at=DECISION,state="rejected",reason=reason)
    with pytest.raises(HTTPException):
        freeze(case,Action(case=case["id"],at=DECISION,kind="paper"),CFG)


def test_separate_identity_and_protected_plan():
    original=rules_for("normalized")
    assert RULES["rule_version"] != original["rule_version"]
    for key, value in original["variants"]["normalized"].items():
        if key not in {"name","sweep","reaction","confirmation","context_uses"}:
            assert CFG[key] == value
    case, = run()[0]
    for args in [dict(risk_pct=1), dict(levels=(20030,20031,20000))]:
        with pytest.raises(HTTPException):
            freeze(case,Action(case=case["id"], at=DECISION, kind="paper", **args),CFG)


def test_failed_checkpoint_is_not_the_initial_quote():
    case, = run(late_spread=19)[0]
    assert case["scan_quote"]["spread"] == 3
    assert case["gates"]["spread"] == "STALE_OR_WIDE_QUOTE"
    failures = [x for x in case["checkpoints"] if x["wide"] or x["stale"]]
    assert [x["at"] for x in failures] == [DECISION]
    assert failures[0]["quote"]["spread"] == 19
    assert case["plan"]["planned_R"] == 2
    assert case["gates"]["plan"] == "SPREAD_RISK"
    assert case["events"][-1]["state"] == "rejected"


def test_grade_distinguishes_geometry_from_tradability():
    from research_backend.app.midnight_grade import grade
    case, = run(calendar=None)[0]
    result = grade(case)
    assert result["tradability"] == "UNKNOWN_CALENDAR"
    assert result["plan"] == "PASS" and result["size"] == "NOT_ADMITTED"
    assert case["events"][-1]["state"] == "rejected"


def pending(last_ms, cutoff, close):
    from research_backend.app.midnight_execution import simulate
    case, = run()[0]
    ms = DECISION * 1000
    ticks = np.array([[ms,20020,20023], [ms+last_ms,20031,20034]])
    simulate([case], ticks, {}, DECISION+close, DECISION+cutoff, RULES, CFG, CAL)
    return case["events"][-1]


def test_stale_deadline_is_causal_and_inclusive():
    assert pending(5000, 6, 60)["state"] == "filled"
    at_timeout = pending(10226, 6, 60)
    assert at_timeout == pending(10226, 12, 60)
    assert at_timeout["reason"] == "STALE_QUOTE"
    assert at_timeout["ms"] == at_timeout["last_quote_ms"] + at_timeout["max_age_ms"] + 1
    assert at_timeout["max_age_ms"] == 5000


def test_late_quote_cannot_rewrite_pending_expiry():
    expiry = pending(12000, 4, 4)
    assert expiry == pending(12000, 15, 4)
    assert expiry["reason"] == "NO_RETEST"
    assert expiry["ms"] == (DECISION+4)*1000
