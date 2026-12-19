"""Fixed, synthetic inputs only. No fitting, session state, account, provider or clock."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from random import Random

import pytest

from research_backend.app import walk_forward as wf


BASE = datetime.fromisoformat("2025-01-06T10:00:00+05:30")
AS_OF = int(datetime.fromisoformat("2028-01-01T00:00:00Z").timestamp()*1000)


def point(i, **changes):
    session, j = divmod(i,4)
    local = BASE+timedelta(days=session+2*(session//5),minutes=10*j)
    start = int(local.timestamp()*1000)
    base = (15000,8000,-10000,9000)[j]
    p = dict(parent=f"{i:064x}", session="NSE:"+local.date().isoformat(), decision_ms=start,
             deadline_ms=start+330000, recorded_ms=start+330001, known_ms=start-100,
             baseline_bps=base, net_bps=max(0,base), traded=base>0, shadow=True,
             cost_bps=100, ledger_ok=True)
    return dict(p, **changes)


def sample(days=40):
    return [point(i) for i in range(days*4)]


def evaluate(rows, **options):
    result = wf.validate(rows,as_of_ms=AS_OF,**options)
    assert result["promotion_authority"] is result["order_authority"] is False
    return result


def test_five_chronological_session_bands_and_after_cost_comparisons():
    rows = sample()
    report = evaluate(rows)
    assert (report["verdict"], report["reason"], report["reasons"]) == ("PASS","PASSED",[])
    assert (report["submitted"],report["resolved"],report["sessions"],report["shadow_sessions"]) == (
        160,128,32,32)
    assert report["unknown"] == report["purged"] == report["embargoed"] == 0
    assert (report["lower_bps"],report["no_action_lower_bps"],report["uncertainty_bps"]) == (2500,8000,0)
    assert report["drift"] is False
    assert len(report["windows"]) == 3
    blocks = [report["development"],*report["windows"],report["holdout"]]
    for i,block in enumerate(blocks):
        assert block["first_session"] == rows[i*32]["session"]
        assert block["last_session"] == rows[(i+1)*32-1]["session"]
        assert block["resolved"] == 32 and block["sessions"] == 8
        if i:
            prior = blocks[i-1]
            assert block["train_known_through_ms"] == prior["known_through_ms"] < block["start_ms"]
            assert block["train_last_session"] == prior["last_session"]
            assert prior["end_ms"]+wf.EMBARGO_MS < block["start_ms"]
    totals = report["overall"]
    assert (totals["expectancy_bps"],totals["baseline_bps"],totals["improvement_bps"]) == (8000,5500,2500)
    assert (totals["stress_bps"],totals["stress_improvement_bps"]) == (7925,2425)
    assert (totals["drawdown_bps"],totals["baseline_drawdown_bps"],totals["worst_day_bps"]) == (0,10000,32000)
    assert (totals["tail_bps"],totals["turnover_bps"],totals["no_trade_bps"],totals["concentration_bps"]) == (
        0,7500,2500,313)


def test_immutable_policy_and_shuffle_invariance():
    rules = wf.policy()
    rules["min_resolved"] = 1
    assert wf.policy()["min_resolved"] == 100
    assert wf.policy()["min_shadow_sessions"] == 20 and wf.policy()["min_sessions"] == 30
    assert wf.policy()["drawdown_limit_bps"] == 100000
    rows = sample()
    before = deepcopy(rows)
    output = evaluate(rows)
    assert rows == before
    Random(900).shuffle(rows)
    encoded = json.dumps(output)
    assert encoded == json.dumps(evaluate(rows))
    def exact(value):
        if type(value) is dict:
            return all(exact(v) for v in value.values())
        if type(value) is list:
            return all(map(exact,value))
        return type(value) in (bool,int,str) or value is None
    assert exact(output) and exact(wf.policy())


@pytest.mark.parametrize("problem,code", [
    ("duplicate","DUPLICATE_PARENT"), ("late","LATE_SOURCE"), ("future","NOT_HISTORICAL"),
    ("reversed","NOT_HISTORICAL"), ("early_receipt","NOT_HISTORICAL"),
    ("zero_fill","INVALID_HORIZON"), ("unsafe","LEDGER_ERROR")])
def test_invalid_evidence_cannot_hide_in_a_purged_overlap(problem,code):
    rows = sample()
    extra = dict(rows[0],parent="e"*64)
    if problem == "duplicate":
        extra["parent"] = rows[1]["parent"]
    elif problem == "late":
        extra["known_ms"] = extra["decision_ms"]+1
    elif problem == "future":
        extra["recorded_ms"] = AS_OF
    elif problem == "reversed":
        extra["deadline_ms"] = extra["decision_ms"]-1
    elif problem == "early_receipt":
        extra["recorded_ms"] = extra["deadline_ms"]-1
    elif problem == "zero_fill":
        extra["deadline_ms"] = extra["decision_ms"]
    else:
        extra["ledger_ok"] = False
    outcome = evaluate(rows+[extra])
    assert outcome["verdict"] == "FAIL" and outcome["reason"] == code
    assert outcome["overall"] is outcome["lower_bps"] is outcome["holdout"] is None


def test_purge_and_embargo_use_closed_horizon_then_publication_without_peeking():
    rows = sample()
    first = rows[0]
    extra = []
    for i,delta in enumerate((0,1,wf.EMBARGO_MS)):
        t = first["deadline_ms"]+delta
        extra.append(dict(first,parent=f"{1000+i:064x}",decision_ms=t,deadline_ms=t+10,recorded_ms=t+11))
    # A result first known exactly at the next band's first decision cannot train it.
    rows[31]["recorded_ms"] = rows[32]["decision_ms"]
    outcome = evaluate(rows+extra)
    assert outcome["purged"] == 1 and outcome["embargoed"] == 3
    assert outcome["windows"][0]["start_ms"] == rows[33]["decision_ms"]
    assert outcome["windows"][0]["train_known_through_ms"] < rows[33]["decision_ms"]
    assert outcome["resolved"] == 127
    # Altering a purged payoff must not change any validation statistic.
    extra[0].update(net_bps=-999999999)
    assert outcome == evaluate(rows+extra)


def test_no_unknown_is_converted_into_a_zero_or_hidden_by_a_split():
    assert evaluate([])["reason"] == "INSUFFICIENT_EVIDENCE"
    for i in (0, 44, 159):
        rows = sample()
        rows[i].update(net_bps=None, traded=False)
        out = evaluate(rows)
        assert (out["verdict"],out["reason"],out["unknown"]) == ("UNKNOWN","UNRESOLVED_PAIRS",1)
        assert out["unknown_bps"] == 63 and out["lower_bps"] is out["drift"] is None
    rows = sample()
    rows[4].update(deadline_ms=rows[4]["decision_ms"], net_bps=None, baseline_bps=None, traded=False)
    assert evaluate(rows)["reason"] == "UNRESOLVED_PAIRS"
    unresolved = [dict(p, baseline_bps=None) for p in sample()]
    result = evaluate(unresolved)
    assert result["resolved"] == 0 and result["unknown_bps"] == 10000
    assert result["overall"]["expectancy_bps"] is result["overall"]["drawdown_bps"] is None


def test_independent_count_session_and_eligible_shadow_gates_exclude_development():
    # Seven development sessions, then 10 x 4 plus 20 x 3 out of sample.
    rows = [dict(r,shadow=i//4>=17) for i,r in enumerate(sample(37)) if i//4<17 or i%4!=3]
    exact = evaluate(rows)
    assert (exact["resolved"],exact["sessions"],exact["shadow_sessions"]) == (100,30,20)
    assert exact["verdict"] == "PASS"
    assert "INSUFFICIENT_EVIDENCE" in evaluate(rows[:-1])["reasons"]
    assert "INSUFFICIENT_SESSIONS" in evaluate(sample(36))["reasons"]
    rows[-1]["shadow"] = False
    assert evaluate(rows)["reason"] == "INSUFFICIENT_SHADOW"


def test_last_band_cannot_improve_validation_or_be_rescued_by_strong_development():
    rows = sample()
    full = evaluate(rows)
    for p in rows[-32:]:
        p.update(net_bps=-1000, baseline_bps=100, traded=True)
    failed = evaluate(rows)
    assert failed["windows"] == full["windows"] and failed["development"] == full["development"]
    assert failed["verdict"] == "FAIL" and "HOLDOUT_FAILED" in failed["reasons"]
    assert failed["drift"] is True and failed["holdout"]["expectancy_bps"] == -1000


def test_stress_and_chronological_instability_can_veto_an_apparent_winner():
    stressed = evaluate([dict(p,cost_bps=4000) for p in sample()])
    assert stressed["lower_bps"] == 2500 and stressed["overall"]["stress_improvement_bps"] == -500
    assert stressed["verdict"] == "FAIL" and stressed["reasons"] == ["STRESS_FAILED"]
    rows = sample()
    for p in rows[64:96]:
        p.update(net_bps=100, baseline_bps=101, traded=True)
    assert "WINDOW_UNSTABLE" in evaluate(rows)["reasons"]


def test_drawdown_uses_exact_peak_to_trough_on_the_full_validation_path():
    rows = [point(i,net_bps=10000, baseline_bps=9000, traded=True, cost_bps=0) for i in range(160)]
    rows[63].update(net_bps=-50000, baseline_bps=-51000)
    rows[64].update(net_bps=-50001, baseline_bps=-51001)
    result = evaluate(rows)
    assert result["overall"]["drawdown_bps"] == 100001
    assert result["reason"] == "DRAWDOWN_LIMIT"
    assert max(w["drawdown_bps"] for w in result["windows"]) == 50001


@pytest.mark.parametrize("prior,final,drift", [(278,32,True),(298,61,False),(192,32,False)])
def test_drift_compares_fractional_means_before_rounding(prior,final,drift):
    rows = sample()
    for part,total in ((rows[32:128],prior),(rows[128:],final)):
        for i,p in enumerate(part):
            delta = total//len(part)+int(i<total%len(part))
            p.update(traded=True,net_bps=500+delta,baseline_bps=500,cost_bps=0)
    out = evaluate(rows)
    assert out["drift"] is drift and ("DRIFT" in out["reasons"]) == drift


def test_whole_session_resampling_is_paired_deterministic_and_search_adjusted():
    def series(clustered, base):
        return [point(i,net_bps=base+(1400 if (i//4 if clustered else i)%2 else -600),
                      baseline_bps=base,cost_bps=0,traded=True) for i in range(160)]
    spread = evaluate(series(False,5000))
    uneven = series(True,5000)
    single = evaluate(uneven,trials=1)
    corrected = evaluate(uneven)
    assert spread["overall"]["improvement_bps"] == corrected["overall"]["improvement_bps"] == 400
    assert spread["lower_bps"] == 400 and spread["uncertainty_bps"] == 0
    assert single["lower_bps"] > 0 >= corrected["lower_bps"]
    assert single["verdict"] == "PASS" and "NONPOSITIVE_LOWER" in corrected["reasons"]
    assert corrected == evaluate(list(reversed(uneven)))
    no_action = evaluate(series(True,0))
    assert "NO_ACTION_LOWER" in no_action["reasons"]


def test_ny_opening_date_follows_dst_and_a_single_venue_is_required():
    def fx(iso, session):
        stamp = int(datetime.fromisoformat(iso).timestamp()*1000)
        return point(0,decision_ms=stamp,deadline_ms=stamp+1000,recorded_ms=stamp+1001,
                     known_ms=stamp,session="FX:"+session)
    before = fx("2026-03-08T20:59:59Z","2026-03-05")
    after = dict(fx("2026-03-08T21:00:00Z","2026-03-08"),parent="1"*64)
    assert evaluate([before,after])["verdict"] == "UNKNOWN"
    with pytest.raises(ValueError):
        evaluate([dict(after,session=before["session"])])
    with pytest.raises(ValueError):
        evaluate([before,point(1)])


@pytest.mark.parametrize("change", [
    dict(parent="private"),dict(extra=True),dict(known_ms=0.0),dict(cost_bps=True),
    dict(net_bps=-10**9-1),dict(traded=False),dict(ledger_ok=1),dict(shadow=1),dict(cost_bps=-1)])
def test_malformed_and_contradictory_inputs_rejected(change):
    with pytest.raises(ValueError,match="Invalid walk-forward evidence"):
        evaluate([point(0,**change)])


def test_configuration_is_bounded():
    for n in (0,33,True,1.2):
        with pytest.raises(ValueError):
            evaluate([],trials=n)
    with pytest.raises(ValueError):
        evaluate([point(0)]*2049)
    with pytest.raises(ValueError):
        wf.validate([],as_of_ms=True)
