"""Exact Indian cash-equity simulation. No databases, providers or accounts."""
from copy import deepcopy
from random import Random

import pytest

from research_backend.app.invest_rebalance import MAX, propose

POLICY = dict(issuer_bps=10000, sector_bps=10000, invested_bps=10000, turnover_bps=10000,
              threshold_bps=0, fee_bps=0, fixed_fee=0)


def holding(issuer="ABC", quantity=0, target=0, price=1000, sector="IT", eligible=True):
    return dict(issuer=issuer, sector=sector, quantity=quantity, price=price, target_bps=target, eligible=eligible)


def preview(*rows, cash=10000, available=None, unsettled=0, **settings):
    return propose(list(rows), cash=cash, available=cash if available is None else available,
                   unsettled=unsettled, policy=dict(POLICY, **settings))


def test_simultaneous_hold_add_reduce_exit_and_after_cost_totals():
    rows = [holding("A_1",10,2000), holding("B-2",15,500,sector="it"),
            holding("C.3",10,0,sector="Auto & Components (EV)"), holding("D4",0,0,sector="Power + Oil/Gas")]
    source = deepcopy(rows)
    settings = dict(cash=60000, available=40000, unsettled=5000, fee_bps=11, fixed_fee=7)
    plan = preview(*reversed(rows), **settings)
    assert plan == preview(*rows, **settings)
    assert source == rows
    assert plan["status"] == "PROPOSED" and plan["reasons"] == [] and plan["order_authority"] is False
    assert (plan["currency"], plan["scale"], plan["fees"], plan["turnover"], plan["turnover_bps"]) == (
        "INR", 100, 54, 30000, 3000)
    before, after = plan["before"], plan["after"]
    assert before["nav"] == 100000 and before["invested"] == 35000
    assert (after["cash"], after["available"], after["reserved"], after["unsettled"]) == (49982,29982,20000,24964)
    assert (after["invested"], after["nav"], after["invested_bps"]) == (25000,99946,2502)
    assert {"sector":"IT", "value":25000, "bps":2502} in after["sectors"]
    assert [(r["action"], r["delta"], r["projected_quantity"], r["fee"]) for r in plan["rows"]] == [
        ("ADD",10,20,18), ("REDUCE",-10,5,18), ("EXIT",-10,0,18), ("HOLD",0,0,0)]
    assert [(r["before_bps"], r["after_bps"]) for r in plan["rows"]] == [
        (1000,2002), (1500,501), (1000,0), (0,0)]
    for row in plan["rows"]:
        alternatives = {a["action"]:a["reason"] for a in row["alternatives"]}
        assert set(alternatives) == {"HOLD","ADD","REDUCE","EXIT"}
        assert alternatives[row["action"]] == row["reason"]


def test_sales_and_pending_receipts_cannot_fund_additions_and_no_sale_is_invented():
    sell, buy = holding("AAA",8), holding("BBB",0,2000)
    plan = preview(sell,buy,cash=1000,available=0,unsettled=1000)
    assert plan["status"] == "BLOCKED" and plan["reasons"] == ["AVAILABLE_CASH"]
    assert plan["turnover_bps"] == 10000
    assert [(r["action"], r["delta"]) for r in plan["rows"]] == [("EXIT",-8),("ADD",2)]
    after = plan["after"]
    assert (after["cash"], after["reserved"], after["available"], after["unsettled"]) == (-1000,1000,-2000,9000)
    assert after["nav"] == 10000 and not plan["order_authority"]
    frozen = preview(dict(sell,target_bps=8000),buy,cash=1000,available=0,unsettled=1000)
    assert frozen["rows"][0]["delta"] == 0 and frozen["status"] == "BLOCKED"


def test_one_paise_cost_can_push_an_unchanged_issuer_and_portfolio_over_limit():
    rows = [holding("AAA",5,5000,sector="Software Services"), holding("BBB",0,1000,sector="software  SERVICES")]
    plan = preview(*rows,cash=5000,fixed_fee=1,issuer_bps=5000,sector_bps=6000,invested_bps=6000)
    assert plan["status"] == "BLOCKED" and not plan["before"]["breaches"]
    assert plan["reasons"] == plan["after"]["breaches"] == ["ISSUER_LIMIT","SECTOR_LIMIT","INVESTED_LIMIT"]
    assert plan["rows"][0]["action"] == "HOLD" and plan["rows"][0]["after_bps"] == 5001
    assert plan["after"]["sectors"] == [{"sector":"Software Services", "value":6000, "bps":6001}]


def test_preexisting_breach_does_not_force_a_sale_but_an_explicit_reduction_can_cure_it():
    unchanged = preview(holding(quantity=8,target=8000),cash=2000,issuer_bps=5000)
    assert unchanged["before"] == unchanged["after"]
    assert unchanged["status"] == "BLOCKED" and unchanged["turnover"] == 0
    proposed = preview(holding(quantity=8,target=5000),cash=2000,issuer_bps=5000)
    assert proposed["status"] == "PROPOSED" and proposed["before"]["breaches"] == ["ISSUER_LIMIT"]
    assert proposed["rows"][0]["delta"] == -3 and not proposed["after"]["breaches"]


def test_exact_threshold_turnover_and_fee_rounding():
    at = preview(holding(target=1000,price=333), threshold_bps=1000, fee_bps=1, fixed_fee=10)
    assert (at["turnover"], at["fees"], at["rows"][0]["delta"]) == (999,11,3)
    below = preview(holding(quantity=1,target=1000,price=1),cash=10004,threshold_bps=1000)
    assert below["status"] == "NO_ACTION" and below["reasons"] == ["BELOW_THRESHOLD"]
    above = preview(holding(target=501,price=501),cash=10001,turnover_bps=500)
    assert above["turnover_bps"] == 501 and above["reasons"] == ["TURNOVER_LIMIT"]
    sell = preview(holding(quantity=3,price=333),cash=1,fee_bps=1,fixed_fee=10)
    assert sell["fees"] == 11 and sell["after"]["unsettled"] == 988
    assert sell["after"]["cash"] == 1


def test_no_rounding_into_liquidation_no_unverified_price_and_no_fee_for_a_hold():
    data = preview(holding("AAA",1,1), holding("BBB",2,0,eligible=False),
                   holding("CCC",0,5000,eligible=False),fixed_fee=250)
    assert data["status"] == "NO_ACTION" and data["fees"] == data["turnover"] == 0
    assert data["before"] == data["after"]
    assert [r["reason"] for r in data["rows"]] == ["WHOLE_SHARE_REQUIRED","INELIGIBLE","INELIGIBLE"]
    for r in data["rows"][1:]:
        assert {a["reason"] for a in r["alternatives"]} == {"INELIGIBLE"}


@pytest.mark.parametrize("fee", [dict(fee_bps=10000),dict(fixed_fee=1000),dict(fixed_fee=1001)])
def test_nonpositive_sale_retains_all_shares(fee):
    comparison = preview(holding(quantity=1),cash=0,**fee)
    assert comparison["status"] == "BLOCKED" and comparison["reasons"] == ["NONPOSITIVE_SALE"]
    assert comparison["rows"][0]["action"] == "HOLD"
    assert comparison["before"] == comparison["after"] and comparison["fees"] == 0


def test_empty_and_undefined_nav_never_create_a_weight():
    empty = preview(cash=0)
    assert empty["status"] == "NO_ACTION" and empty["turnover_bps"] is None
    assert empty["before"]["invested_bps"] is None and empty["before"] == empty["after"]
    blocked = preview(holding(target=10000), cash=1000, fixed_fee=1000)
    assert blocked["status"] == "BLOCKED" and blocked["after"]["nav"] == 0
    assert "NONPOSITIVE_NAV" in blocked["reasons"]
    assert blocked["rows"][0]["after_bps"] is None and blocked["after"]["sectors"][0]["bps"] is None


@pytest.mark.parametrize("change", [
    dict(cash=-1), dict(available=10001), dict(unsettled=0.0), dict(cash=True), dict(unsettled=MAX),
    dict(policy=dict(POLICY,threshold_bps=10001)), dict(policy=dict(POLICY,fixed_fee=-1)),
    dict(policy=dict(POLICY,fee_bps=False)), dict(policy={}), dict(rows=[holding(),holding()]),
    dict(rows=[holding("ABC",1,5001),holding("DEF",0,5000)]), dict(rows=[holding(price=0)]),
    dict(rows=[holding(price=True)]), dict(rows=[holding(eligible=1)]), dict(rows=[holding(quantity=-1)]),
    dict(rows=[holding(quantity=MAX)]), dict(rows=[holding(target=10000)],policy=dict(POLICY,fixed_fee=MAX)),
    dict(rows=[holding("risk/private")]), dict(rows=[holding(sector="")]), dict(rows=[holding(sector="IT\nPower")]),
    dict(rows=[dict(holding(),unknown=42)])])
def test_invalid_and_overflow_inputs_are_rejected_without_echoing_content(change):
    args = dict(rows=[holding()],cash=10000,available=10000,unsettled=0,policy=POLICY)
    with pytest.raises(ValueError,match="Invalid paper allocation") as error:
        propose(**(args|change))
    assert "private" not in str(error.value)


def test_seeded_book_invariants_and_order_independence():
    rng = Random(314159)
    for _ in range(200):
        rows = [holding(str(i), rng.randrange(20), rng.randrange(2001), rng.randrange(1,10000),
                        sector=str(i%2), eligible=rng.choice([True,True,False])) for i in range(5)]
        cash = rng.randrange(1,500000)
        options = dict(cash=cash, available=rng.randrange(cash), unsettled=rng.randrange(10000),
                       fixed_fee=rng.randrange(50), fee_bps=rng.randrange(101), threshold_bps=rng.randrange(500),
                       issuer_bps=2500, sector_bps=5000, invested_bps=9000, turnover_bps=6000)
        plan = preview(*rows, **options)
        rng.shuffle(rows)
        assert preview(*rows, **options) == plan
        a,b = plan["before"], plan["after"]
        assert b["nav"] == a["nav"] - plan["fees"]
        assert b["nav"] == b["unsettled"] + b["cash"] + b["invested"]
        assert b["reserved"] == a["reserved"] and b["available"] <= a["available"]
        assert b["unsettled"] >= a["unsettled"]
        assert all(row["projected_quantity"] >= 0 and (row["eligible"] or not row["delta"])
                   for row in plan["rows"])
        if plan["status"] == "PROPOSED":
            assert b["available"] >= 0 and not b["breaches"]
            assert plan["turnover"]*10000 <= options["turnover_bps"]*a["nav"]
            assert b["invested"]*10000 <= options["invested_bps"]*b["nav"]
            assert all(s["value"]*10000 <= options["sector_bps"]*b["nav"] for s in b["sectors"])
            assert all(r["projected_quantity"]*r["price"]*10000 <= options["issuer_bps"]*b["nav"]
                       for r in plan["rows"])
