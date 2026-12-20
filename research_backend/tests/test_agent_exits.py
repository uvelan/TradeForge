"""Historical reward, risk and settlement boundaries for the managed replay."""
from collections import Counter

from research_backend.app import agent_charges, agent_entries, agent_exits
from research_backend.app.agent_replay import MINUTE


def session(closes, venue="NSE"):
    bars = [[i*MINUTE,10000,max(10000,z)+2,min(10000,z)-2,z,100] for i,z in enumerate(closes)]
    return dict(venue=venue,bars=bars,scale=100000 if venue=="FX" else 100)


def test_selection_does_not_read_future_price_or_partial_windows():
    s = session([10015]*60+[1])
    evidence = dict(estimate=12)
    assert agent_exits.screen(s,59,"BUY",evidence,1,15) is None
    assert evidence["minimum_net"] == evidence["expected_net"] == 3
    s["bars"][60][4] = 900000
    assert agent_exits.screen(s,59,"BUY",evidence,1,15) is None
    assert evidence["expected_net"] == 3
    assert agent_exits.screen(s,59,"BUY",dict(estimate=13),1,15) == "reward"
    assert agent_exits.screen(s,58,"BUY",evidence,1,15) == "reward_history"
    s["bars"].pop(30)
    assert agent_exits.screen(s,59,"BUY",evidence,1,15) == "reward_history"


def test_fx_rewards_are_directional_and_capped_and_positive_even_with_zero_fees():
    s = session([9994,9986,9978,9972,9950]*4,"FX")
    for bar in s["bars"][3::5]:
        bar[1] = 9972
    p = dict(estimate=10)
    assert agent_exits.screen(s,19,"SELL",p,1000,5) is None
    assert p["minimum_net"]==10 and p["expected_net"]==17
    assert agent_exits.screen(s,19,"BUY",dict(estimate=10),1000,5)=="reward"
    flat = session([10000]*20,"FX")
    assert agent_exits.screen(flat,19,"SELL",dict(estimate=0),1000,5)=="reward"


def test_cash_stops_and_trailing_exits_use_open_after_decision_without_future_gaps():
    s = session([10000,9990,10005])
    s["bars"][2][1] = 9994
    e = agent_exits.evaluate(s,0,"BUY",dict(estimate=10),1,15)
    assert (e["held"],e["exit_reason"],e["exit_mark"],e["closing"])==(1,"stop",9990,9994)
    s["bars"][2][0] += MINUTE
    assert "skip" in agent_exits.evaluate(s,0,"BUY",dict(estimate=10),1,15)
    s = session([10000,10019,10008,10020,10010,9990])
    e = agent_exits.evaluate(s,0,"BUY",dict(estimate=10),1,15)
    assert (e["held"],e["exit_reason"],e["closing"])==(4,"trail",10000)
    s = session([10000,10002,10004])
    e = agent_exits.evaluate(s,0,"BUY",dict(estimate=10),1,2)
    assert e["exit_reason"]=="time" and e["closing"]==10004


def test_fx_short_exit_uses_ask_at_next_open_and_starts_cooldown_on_fill():
    s = session([10000,10006,10009]+[10001]*28,"FX")
    s["bars"][2][1]=10007
    p = dict(estimate=10,edge=10005)
    q = {MINUTE:(3,9),2*MINUTE:(4,12)}
    e = agent_exits.evaluate(s,0,"SELL",p,1000,5)
    assert e["exit_reason"]=="breakout" and e["held"]==1 and e["closing"]==10007
    agent_charges.attach("FX",[e],q,1000,e["held"])
    assert e["charges"]==dict(commission=8,spread=4)
    assert e["reserve"]==11
    result=dict(signals=[],rejected=Counter(),reward_checks=[],overlapping=0,cooling=0,horizon=5)
    batches={i*MINUTE:[("h1_m5",s,i-1,"SELL",p.copy(),result,q)] for i in (1,16,17)}
    agent_entries._resolve(batches,dict(capital=1000000,quantity=1000,override=None))
    assert result["cooling"]==1 and [e["at"] for e in result["signals"]]==[MINUTE,17*MINUTE]
    assert result["signals"][1]["exit_reason"]=="time"


def test_targeted_cash_move_covers_charges_without_chasing_and_target_uses_next_open():
    s = session([10010]*15)
    proof = dict(estimate=11)
    assert agent_entries._momentum(s,14,proof,"BUY",1,fx=False) == "entry_impulse"
    proof["estimate"] = 10
    assert agent_entries._momentum(s,14,proof,"BUY",1,fx=False) is None
    assert proof["typical_range"] == 14 and proof["impulse"] == 10
    s["bars"][-1][2] = s["bars"][-1][4] = 10015
    assert agent_entries._momentum(s,14,proof,"BUY",1,fx=False) == "impulse"
    s = session([10000,10012,10013,10001])
    s["bars"][3][1] = 10004
    e = agent_exits.evaluate(s,0,"BUY",proof,1,15,targeted=True)
    assert (e["exit_reason"],e["held"],e["closing"]) == ("target",2,10004)
    s["bars"].pop()
    assert "skip" in agent_exits.evaluate(s,0,"BUY",proof,1,15,targeted=True)


def test_targeted_three_vote_fx_requires_extra_net_reward_rounded_up():
    s = session([10000,10000,10000,10000,10023]*4,"FX")
    for bar in s["bars"]:
        bar[2] = 10048
    proof = dict(estimate=11,support=["M15","H1","D1"])
    assert agent_exits.screen(s,19,"BUY",proof,1000,5,targeted=True) == "reward"
    assert (proof["expected_net"],proof["minimum_net"]) == (12,17)
    proof["support"].append("H4")
    assert agent_exits.screen(s,19,"BUY",proof,1000,5,targeted=True) is None
    assert proof["minimum_net"] == 11


def test_targeted_short_protection_needs_a_prior_close_above_cost():
    s = session([10000,9990,9991,9989,9990,9997],"FX")
    s["bars"][5][1] = 9996
    proof = dict(estimate=10,edge=10005)
    e = agent_exits.evaluate(s,0,"SELL",proof,1000,5,targeted=True)
    assert (e["exit_reason"],e["held"],e["closing"]) == ("protect",4,9996)
    assert agent_exits.evaluate(s,0,"SELL",proof,1000,5)["exit_reason"] == "time"
