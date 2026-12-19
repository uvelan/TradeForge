"""Synthetic review envelopes with real statistical gates. No accounts or external access."""
from copy import deepcopy
from datetime import datetime, timedelta
from functools import lru_cache

import pytest

from research_backend.app import activation_rules as rules, walk_forward
from research_backend.app.markets.contracts import digest


@lru_cache(maxsize=8)
def _fixture(venue,first):
    first = datetime.fromisoformat(first)
    assert first.weekday() == 0 and first.utcoffset() == timedelta(0)
    def session(day):
        # At 04:30 UTC the New York 17:00 session began on the previous day.
        opening = day.date()-timedelta(days=int(venue=="FX"))
        return f"{venue}:{opening.isoformat()}"
    registration = first-timedelta(days=3)
    at = int((first+timedelta(weeks=30)).timestamp())*1000
    points, actual = [], []
    for i in range(150):
        day = first+timedelta(days=i+2*(i//5))
        for slot,value in enumerate((12000,-3000,-5000,6000)):
            start = int((day+timedelta(minutes=30*slot)).timestamp())*1000 + 3000
            points.append(dict(parent=digest(["fixture",venue,start]),session=session(day),
                               decision_ms=start,deadline_ms=start+330000,recorded_ms=start+331000,
                               known_ms=start-200,traded=slot!=2,shadow=True,cost_bps=100,ledger_ok=True,
                               net_bps=value if slot!=2 else 0,baseline_bps=value))
            actual.append(value//10)
    report = walk_forward.validate(points,as_of_ms=at)
    assert report["verdict"] == "PASS"
    return int(registration.timestamp())*1000, session(registration), report, actual


def make_pass(venue="NSE",tick_size=None,first="2025-01-06T04:30:00+00:00"):
    """Independent forward-shaped fixtures. Proof and ledger lookup remain caller responsibilities."""
    registered, session, report, actual = deepcopy(_fixture(venue,first))
    fx = venue == "FX"
    tick = (1 if fx else 5) if tick_size is None else tick_size
    symbol = "AUDUSD" if fx else "TEST"
    issuer = symbol if fx else "INE000A01001"
    identity = digest([venue,issuer])
    terms = dict(peer=None,max_spread=None,min_move=(20 if fx else 3)*tick)
    version = "FX_GAP_V1_MOVE" if fx else "CASH_TREND_V1_MOVE"
    challenger = dict(version=version,terms=terms,definition=digest([version,terms]),
                      id=digest([identity,version,terms]))
    plan = dict(mode="FORWARD",order_authority=False,promotion_authority=False,
                venue=venue,symbol=symbol,identity=identity,issuer=issuer,
                account="desk_fx_v1" if fx else "desk_india_v1",registered_ms=registered,session=session,
                challenger=challenger,signature=digest("signature"),settings=digest("settings"),
                controls=digest("controls"),terms=digest("terms"),implementation=digest("code"),
                previous=None,policy=walk_forward.policy(),trials=13,sessions=150,cap=12,bucket_ms=1800000)
    doc = dict(mode="FORWARD",order_authority=False,promotion_authority=False,
               protocol=digest(["STUDY_V1/walk/protocol",plan]),tail=digest("tail"),
               at_ms=report["as_of_ms"],registered_ms=registered,symbol=symbol,venue=venue,
               report=report,audit=dict(controls=plan["controls"],head=digest("head"),actual=actual,study_error=False))
    return doc,plan


def evaluate(doc,plan,**changes):
    options = dict(matched=True,enabled=True,compatible=True,now_ms=doc["at_ms"])
    return rules.assess(doc,plan,**(options|changes))


@pytest.mark.parametrize("venue,tick", [("FX",1),("FX",5),("NSE",5),("BSE",10)])
def test_current_reconciled_review_can_only_recommend_staging(venue,tick):
    doc,plan = make_pass(venue,tick)
    before = deepcopy((doc,plan))
    assert evaluate(doc,plan) == "STAGE"
    assert evaluate(doc,plan,now_ms=doc["at_ms"]+rules.MAX_AGE_MS) == "STAGE"
    assert evaluate(doc,plan,now_ms=doc["at_ms"]+rules.MAX_AGE_MS+1) == "STALE"
    assert evaluate(doc,plan,now_ms=doc["at_ms"]-1) == "INVALID_EVIDENCE"
    assert before == (doc,plan)
    assert doc["report"]["sessions"] == 120
    terms = plan["challenger"]["terms"]
    floor = terms["min_move"]
    assert not rules.permits(venue,tick,terms,0)
    for side in (-1,1):
        assert not rules.permits(venue,tick,terms,side*(floor-tick))
        assert rules.permits(venue,tick,terms,side*floor)
        assert rules.permits(venue,tick,terms,side*(floor+tick))


@pytest.mark.parametrize("venue,before", [
    ("FX","2025-08-04T20:59:59Z"), ("FX","2025-12-01T21:59:59Z"),
    ("NSE","2025-08-04T18:29:59Z"), ("BSE","2025-08-04T18:29:59Z")])
def test_crossing_the_review_session_expires_even_a_one_second_old_report(venue,before):
    first = "2025-05-05T04:30:00+00:00" if before.startswith("2025-12") else "2025-01-06T04:30:00+00:00"
    doc,plan = make_pass(venue,first=first)
    at = int(datetime.fromisoformat(before).timestamp())*1000
    doc["at_ms"] = doc["report"]["as_of_ms"] = at
    assert evaluate(doc,plan,now_ms=at+999) == "STAGE"
    assert evaluate(doc,plan,now_ms=at+1000) == "STALE"


def test_a_recently_closed_backlog_cannot_refresh_an_old_holdout():
    doc,plan = make_pass("FX",first="2025-07-07T04:30:00+00:00")
    assert doc["at_ms"] == int(datetime.fromisoformat("2026-02-02T04:30:00Z").timestamp())*1000
    doc["at_ms"] = doc["report"]["as_of_ms"] = doc["report"]["holdout"]["end_ms"] + 7*86400000
    assert evaluate(doc,plan) == "STAGE"
    doc["at_ms"] += 1
    doc["report"]["as_of_ms"] = doc["at_ms"]
    assert evaluate(doc,plan) == "STALE"


@pytest.mark.parametrize("change,reason", [
    (dict(enabled=False),"DISABLED"),(dict(compatible=False),"INCOMPATIBLE"),
    (dict(matched=None),"ARCHIVED"),(dict(matched=False),"INVALID_EVIDENCE"),
    (dict(enabled=1),"INVALID_EVIDENCE"),(dict(matched=1),"INVALID_EVIDENCE"),
    (dict(compatible="yes"),"INVALID_EVIDENCE"),(dict(now_ms=True),"INVALID_EVIDENCE")])
def test_only_explicit_boolean_proof_and_opt_in_are_accepted(change,reason):
    doc,plan = make_pass()
    assert evaluate(doc,plan,**change) == reason


def test_no_synthetic_authoritative_or_changed_protocol_can_stage():
    doc,plan = make_pass()
    for target in (doc,plan,doc["report"],plan["policy"]):
        for field in ("order_authority","promotion_authority"):
            target[field] = True
            assert evaluate(doc,plan) != "STAGE"
            target[field] = False
    assert evaluate(dict(doc,mode="SYNTHETIC"),plan) == "INVALID_EVIDENCE"
    assert evaluate(dict(doc,report=None),plan) == "INVALID_EVIDENCE"
    assert evaluate(dict(doc,audit={}),plan) == "INVALID_EVIDENCE"
    assert evaluate(doc,dict(plan,mode="RESEARCH")) == "INVALID_EVIDENCE"
    for change in (dict(trials=1),dict(sessions=40),dict(cap=13),dict(bucket_ms=1),
                   dict(policy=dict(plan["policy"],min_resolved=1)),dict(symbol="OTHER"),
                   dict(account="demo"),dict(identity="f"*64),dict(issuer="FAKE")):
        assert evaluate(doc,dict(plan,**change)) != "STAGE"
    assert evaluate(dict(doc,registered_ms=doc["registered_ms"]+1),plan) == "INVALID_EVIDENCE"
    assert rules.assess({},None,matched=True,enabled=True,compatible=True,now_ms=100) == "INVALID_EVIDENCE"


def test_only_an_exact_move_only_challenger_survives():
    doc,plan = make_pass()
    challenger = plan["challenger"]
    for change in (dict(version="FX_GAP_V1_MOVE"),dict(id=""),dict(definition="x"),
                   dict(extra=True), dict(terms=dict(challenger["terms"],min_move=16))):
        assert evaluate(doc,dict(plan,challenger=dict(challenger,**change))) != "STAGE"
    for edits in (dict(min_move=0),dict(min_move=14),dict(min_move=15.0),dict(min_move=True),
                  dict(peer="other"),dict(max_spread=1),dict(callback="not a rule")):
        with pytest.raises(ValueError):
            rules.permits("NSE",5,dict(challenger["terms"],**edits),15)
    for venue,tick,change in (("FX",1,20),("NSE",0,15),("NSE",True,15),("BSE",5,14),
                              ("NSE",5,True),("NSE",5,15.0),("UNKNOWN",5,15)):
        with pytest.raises(ValueError):
            rules.permits(venue,tick,challenger["terms"],change)


def test_ledger_and_statistics_are_required_even_on_a_pass():
    doc,plan = make_pass()
    audit = doc["audit"]
    for change in (dict(study_error=True),dict(study_error=0),dict(head=None),dict(order_authority=True),
                   dict(actual=[]),dict(actual=[1.0]*600),dict(actual=[True]*600)):
        assert evaluate(dict(doc,audit=dict(audit,**change)),plan) != "STAGE"
    audit["actual"][0] = None
    assert evaluate(doc,plan) == "INSUFFICIENT"
    doc,plan = make_pass()
    report = doc["report"]
    for change in (dict(lower_bps=0),dict(no_action_lower_bps=0),dict(unknown=1),
                   dict(unknown_bps=1),dict(trials=12),dict(resolved=99),dict(shadow_sessions=19),
                   dict(sessions=29),dict(windows=report["windows"][:2]),dict(as_of_ms=1),
                   dict(reasons=["DRIFT"]),dict(uncertainty_bps=None),dict(mode="SYNTHETIC")):
        assert evaluate(dict(doc,report=dict(report,**change)),plan) != "STAGE"
    report["holdout"]["stress_improvement_bps"] = 0
    assert evaluate(doc,plan) == "REVIEW_FAILED"


def test_failed_unknown_and_drift_have_distinct_retention_reasons():
    doc,plan = make_pass()
    doc["report"].update(verdict="UNKNOWN",reason="UNRESOLVED_PAIRS",reasons=["UNRESOLVED_PAIRS"])
    assert evaluate(doc,plan) == "INSUFFICIENT"
    doc["report"].update(verdict="FAIL",reason="HOLDOUT_FAILED",reasons=["HOLDOUT_FAILED"])
    assert evaluate(doc,plan) == "REVIEW_FAILED"
    doc["report"].update(drift=True,reasons=["HOLDOUT_FAILED","DRIFT"])
    assert evaluate(doc,plan) == "DRIFT"


def test_fold_leakage_undercoverage_and_drawdown_cannot_hide_behind_the_summary():
    doc,plan = make_pass()
    report = doc["report"]
    first = report["windows"][0]
    for change in (dict(train_known_through_ms=first["start_ms"]),dict(start_ms=report["development"]["end_ms"]),
                   dict(sessions=29),dict(resolved=29),dict(expectancy_bps=-1),dict(first_session="FX:bad"),
                   dict(drawdown_bps=100001),dict(stress_drawdown_bps=100001),dict(baseline_bps=None),
                   dict(stress_bps=first["expectancy_bps"]+1)):
        report["windows"][0] = dict(first,**change)
        assert evaluate(doc,plan) != "STAGE"
    report["windows"][0] = first
    report["overall"]["drawdown_bps"] = 100001
    assert evaluate(doc,plan) == "REVIEW_FAILED"
