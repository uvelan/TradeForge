from datetime import UTC, date, datetime

import numpy as np
import pytest
from fastapi import HTTPException

from research_backend.app.midnight_detector import detect, gap
from research_backend.app.midnight_execution import simulate
from research_backend.app.midnight_market import Bar, IST, aggregate, stamp
from research_backend.app.midnight_policy import calendar_gate, impulse, plan, position_size
from research_backend.app.midnight_routes import Action, RULES, freeze

CFG=RULES["variants"]["strict"]
BASE=RULES["variants"]["baseline"]


@pytest.mark.parametrize("day,expected",[(date(2026,6,12),"09:30"),(date(2026,1,12),"10:30")])
def test_midnight_anchor(day,expected):
    assert datetime.fromtimestamp(stamp(day),IST).strftime("%H:%M")==expected


def test_contiguous_fvg_requires_positive_width_and_all_minutes():
    a,b,c=[Bar(t,10,12,8,10,1) for t in (0,180,360)]
    assert gap(a,b,Bar(360,14,17,12,14,1),180) is None
    assert gap(a,b,Bar(540,14,17,13,14,1),180) is None
    assert gap(a,b,Bar(360,14,17,13,14,1),180)["known"]==540
    assert aggregate({0:a,120:c},0,180) is None


def test_no_future_minute_leaks_into_midnight():
    day=date(2026,6,12)
    at=stamp(day)
    b=Bar(at,10,12,9,11,4)
    q=np.array([[at*1000+9,10,11]])
    _,result=detect("GBPUSD",day,{at:b},q,None,BASE,RULES,"baseline",at)
    assert result["midnight"] is None and result["bars_3m"]==0


def test_calendar_needs_both_published_coverage_intervals_and_excludes_boundary():
    when=12345
    coverage=[dict(currency=s,start=0,end=20000,published=when) for s in ("GBP","USD")]
    data=dict(coverage=coverage,events=[])
    assert calendar_gate(data,["GBP","USD"],when,30)=="PASS"
    coverage[0]["published"]+=1
    assert calendar_gate(data,["GBP","USD"],when,30)=="UNKNOWN_CALENDAR"
    coverage[0]["published"]=0
    data["events"]=[dict(currency="GBP",impact="high",at=when+1800,published=when)]
    assert calendar_gate(data,["GBP","USD"],when,30)=="NEWS_BLACKOUT"


def test_displacement_risk_and_size_boundaries():
    hist=[Bar(0,100,110,98,108,10)]*20
    assert not impulse(Bar(180,109,111,99,110,30),hist,CFG)["passed"]
    assert plan("long",10000,9790,{"high":10600},CFG,1)[1]=="STOP_TOO_FAR"
    assert plan("long",10000,9990,{},CFG,1)[1]=="NO_TARGET"
    assert plan("long",10000,9990,{"high":10001},CFG,1)[1]=="INSUFFICIENT_REWARD"
    assert plan("long",10000,9990,{"high":10200},CFG,12)[1]=="SPREAD_RISK"
    size=position_size(49,CFG)
    assert size["units"]==102000 and size["risk_usd"]==pytest.approx(49.98)


def example():
    return dict(id="a"*20,symbol="AUDUSD",branch="long",decision=600,decision_quote={"ms":600000},
                entry_gap={"lo":89,"hi":100},sweep={"extreme":90},events=[dict(at=600,state="qualified")],
                plan=dict(entry=100,stop=90,target=120,risk=10,planned_R=2))


def test_formation_tick_cannot_fill_and_bid_touch_is_distinct_from_ask_fill():
    c=example()
    ticks=np.array([[600000,98,100],[600001,100,102],[600002,98,100],[600003,120,122]])
    simulate([c],ticks,{},700,601,RULES,BASE)
    assert c["retest"]["ms"]==600001 and not c["retest"]["executable"]
    fill,exit=c["events"][-2:]
    assert (fill["ms"],fill["side"],exit["ms"],exit["side"],exit["net_R"])==(600002,"ask",600003,"bid",2)


def test_same_bar_opposite_quote_sequences_produce_different_outcomes():
    def close(exits):
        c=example()
        ticks=np.array([[600001,98,100]]+[[600005+i,b,b+2] for i,b in enumerate(exits)])
        simulate([c],ticks,{},700,601,RULES,BASE)
        return c["events"][-1]["reason"]
    assert close([89,121])=="STOP" and close([121,89])=="TARGET"


def test_no_unresolved_exit_before_session_end_quote_arrives():
    c=example()
    q=np.array([[600001,98,100],[605010,110,112]])
    simulate([c],q,{},605,605,RULES,BASE)
    assert c["events"][-1]["state"]=="filled"
    c=example()
    simulate([c],q,{},605,606,RULES,BASE)
    assert c["events"][-1]["reason"]=="TIME_EXIT"


def test_operator_plan_is_exact_and_pass_has_no_order():
    c=example()
    assert freeze(c,Action(case=c["id"],at=600,kind="pass"),BASE)=={}
    assert freeze(c,Action(case=c["id"],at=600,kind="paper"),BASE)["level_source"]=="mechanical"
    for body in (Action(case=c["id"],at=601,kind="paper"),Action(case=c["id"],at=600,kind="paper",levels=(100,100,110))):
        with pytest.raises(HTTPException):
            freeze(c,body,BASE)


@pytest.mark.parametrize("break_close,tick_count,missing,expected",[
    (10060,40,False,"armed"),             # Wick breaks 10065; close falls short.
    (10130,10,False,"VOLUME_NOT_ABOVE_MEDIAN"),
    (10130,40,True,"MISSING_MINUTE"),
    (10130,40,False,"qualified"),
])
def test_independent_long_break_and_volume(break_close,tick_count,missing,expected):
    day=date(2026,2,17)
    start=stamp(day)
    minutes={}
    ticks=[]
    for i in range(43):
        price=10000 if i<30 else 10020 if i<35 else 10048
        o,h,l,c=price,price+5,price-5,price+1
        if i in (31,36):
            h=10075 if i==31 else 10065
        if i==40:
            o,h,l,c=10050,10056,9980,10048
        if i==41:
            o,h,l,c=10049,10135,10048,break_close
        if i==42:
            o,h,l,c=(10130,10135,10100,10126) if break_close>10065 else (10058,10062,10057,10060)
        for j in range(3):
            t=start+i*180+j*60
            if missing and i==41 and j==1:
                continue
            minutes[t]=Bar(t,o,h,l,c,tick_count if i==41 else 10) if j==0 else Bar(t,c,c,c,c,10)
            ticks.append([t*1000,minutes[t].o,minutes[t].o+2])
    candidates,_=detect("AUDUSD",day,minutes,np.array(ticks),None,BASE,RULES,"baseline",start+43*180)
    c=next(c for c in candidates if c["arm"]==start+41*180 and c["branch"]=="long")
    last=c["events"][-1]
    assert last.get("reason",last["state"])==expected
    if expected=="qualified":
        assert c["entry_gap"]["known"]==c["decision"] and len(set(c["trigger_ids"]))==2
