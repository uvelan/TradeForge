"""Learning can abstain, but cannot replace any existing risk decision."""
from copy import deepcopy
from datetime import timedelta

import pytest
from fastapi import HTTPException

from research_backend.app.midnight_neighbours import Sample, apply_policy, estimate, pivot_structure, vector
from research_backend.app.midnight_routes import Action, freeze
from research_backend.app.midnight_market import Bar, stamp
from research_backend.tests.test_midnight_adaptive import example, CFG, DAY, DECISION


def samples(case, n, state="closed", net=-1):
    coords = vector(case, case["pattern"], case["branch"], (DECISION-stamp(DAY,2))//60)
    return [Sample(str(DAY-timedelta(days=i)), stamp(DAY)-i*86400, coords, state, net)
            for i in range(1,n+1)]


def test_prior_only_and_no_pseudo_losses():
    c = example()
    rows = samples(c, 70, "rejected", None)+samples(c, 15, "unfilled", None)
    rows += [Sample(str(DAY), stamp(DAY)-1, rows[0].coords, "closed", -1),
             Sample(str(DAY-timedelta(days=1)), stamp(DAY), rows[0].coords, "closed", -1)]
    s = estimate(rows, DAY, c)
    assert s["history"]==85 and s["orders"]==15 and s["closed"]==0
    assert s["mean_r"] is None and not s["veto"]
    assert not estimate(samples(c,5),DAY,c)["veto"]
    assert estimate(samples(c,6),DAY,c)["veto"]
    assert not estimate(samples(c,5)+samples(c,3,net=2),DAY,c)["veto"]


def test_adverse_neighbours_skip_without_repricing():
    c = example()
    plan = deepcopy(c["plan"])
    result, = apply_policy([c],[],samples(c,8),DAY)
    assert result["events"][-1]["reason"]=="ADVERSE_HISTORY"
    assert not any(e["state"]=="qualified" for e in result["events"])
    assert result["plan"]==plan


@pytest.mark.parametrize("changes",[
    {"calendar":None},{"late_spread":19},{"volume":60},{"breach":True},{"evening":False}])
def test_neighbours_never_rescue_rejected_cases(changes):
    c = example(**changes)
    expected = deepcopy(c["events"])
    result, = apply_policy([c],[],samples(c,100,net=2),DAY)
    assert result["events"]==expected
    assert result["learning"]["action"]=="risk_block"


def test_pivot_requires_history_and_cannot_be_sent_to_paper():
    c = example()
    c["pattern"]="pivot_retest"
    denied, = apply_policy([],[deepcopy(c)],samples(c,49,net=1),DAY)
    assert denied["events"][-1]["reason"]=="INSUFFICIENT_HISTORY"
    approved, = apply_policy([],[c],samples(c,50,net=1),DAY)
    assert approved["learning"]["action"]=="additional"
    with pytest.raises(HTTPException,match="read-only"):
        freeze(approved,Action(case=c["id"],at=DECISION,kind="paper"),CFG)


def test_pivot_known_before_impulse_and_sweep_cannot_repeat():
    bars = [Bar(i*180,100,104,96,100,8) for i in range(12)]
    bars[6]=Bar(1080,101,103,91,100,8)
    bars[9]=Bar(1620,100,109,96,102,8)
    bars[10]=Bar(1800,102,103,87,89,20)
    bars[11]=Bar(1980,89,90,86,87,8)
    swing, broken, anchor, _, _ = pivot_structure(bars,"short",5)
    assert swing["known"]==anchor.t and broken==bars[10]
    bars[8]=Bar(1440,100,103,90,90,8)
    assert pivot_structure(bars,"short",5) is None
    c = example()
    extra = dict(deepcopy(c),pattern="pivot_retest")
    c["decision"]+=180
    first,second = apply_policy([c],[extra],samples(c,50,net=1),DAY)
    assert first["learning"]["action"]=="additional"
    assert second["events"][-1]["reason"]=="SWEEP_ALREADY_USED"


def test_read_only_policy_contract(client):
    path="/api/midnight/AUDUSD/2024-01-09/"
    assert client.get(path+"strict?policy=learned").status_code==422
    assert client.get(path+"adaptive?policy=unsupported").status_code==422
    response=client.post(path+"adaptive?policy=learned",json={"kind":"paper","at":DECISION,"case":"a"*20})
    assert response.status_code==422 and "policy" in response.text
