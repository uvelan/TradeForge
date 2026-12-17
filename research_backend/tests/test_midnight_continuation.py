from copy import deepcopy
from datetime import timedelta
import numpy as np
import pytest

from research_backend.app import midnight_continuation as policy
from research_backend.app.midnight_market import Bar,stamp
from research_backend.app.midnight_quality import Quality
from research_backend.tests.test_midnight_adaptive import DAY, DECISION, CFG, example


def market():
    minutes={}
    for i,(o,h,l,c) in enumerate([(85,90,84,89),(89,104,86,103),(104,110,100,108)]):
        for k in range(3):
            t=DECISION-540+i*180+k*60
            minutes[t]=Bar(t,o,h,l,c,10)
    q=np.array([[DECISION*1000+i*1000,108,110] for i in range(-60,1100)])
    q[61,1:]=[98,100]
    q[65,1:]=[110,112]
    return q,minutes,dict(risk=20,entry=100)


def test_features_do_not_see_future_ticks_or_minutes():
    q,m,p=market()
    expected=policy.features(q[:61],m,DECISION,"long",p,CFG)
    q[61:,1:]=[101,103]
    m[DECISION]=Bar(DECISION,50,120,40,55,900)
    assert policy.features(q,m,DECISION,"long",p,CFG)==expected
    assert not policy.observe(q,m,DAY,DECISION,"long",p,CFG).touch
    assert policy.observe(q[:63],m,DAY,DECISION,"long",p,CFG) is None


def test_executable_side_quote_age_and_follow_through():
    q,m,p=market()
    def label(ticks):
        return policy.observe(ticks,m,DAY,DECISION,"long",p,CFG)
    good=label(q)
    assert good.touch and good.continuation and good.resolved==DECISION+5
    q[61,1:]=[100,102]
    assert not label(q).touch  # Bid only.
    q[66,1:]=[98,100]
    assert not label(np.delete(q,range(61,66),axis=0)).touch
    q[65,1:]=[98,100]
    assert label(np.delete(q,range(61,65),axis=0)).touch
    q[61,1:]=[98,100]
    q[62,1:]=[80,82]
    assert label(q).continuation is False
    assert label(np.delete(q,range(62,132),axis=0)) is None


def test_continuation_failure_at_closed_boundary_precedes_bounce():
    q,m,p=market()
    q[62:240,1:]=[89,91]
    q[240,1:]=[120,122]
    assert policy.observe(q,m,DAY,DECISION,"long",p,CFG).continuation is False
    q[239,1:]=[92,94]
    assert policy.observe(q,m,DAY,DECISION,"long",p,CFG).continuation is True


def test_nearest_sessions_exclude_unresolved_and_duplicate_days():
    coords=(0,)*9
    def item(i,end=0):
        return policy.Observation(str(DAY-timedelta(days=i)),0,end,coords,False,None)
    rows=[item(i) for i in range(1,20)]+[item(1),item(20,stamp(DAY)),item(0),item(-1)]
    result=policy.predict(rows,coords,DAY)
    assert result["liquidity"]["days"]==19
    assert result["continuation"]["days"]==0 and result["entry_score"] is None
    rows.append(item(20))
    assert policy.predict(rows,coords,DAY)["liquidity"]["probability"] is not None


def test_low_support_cannot_enable_extra_order_or_rescue_a_veto(monkeypatch):
    m=market()
    args=("AUDUSD",DAY,m[1],m[0],None,CFG,{},DECISION,None)
    monkeypatch.setattr(policy,"candidates",lambda *a:[])
    for c in (example(calendar=None),example(late_spread=19),example(volume=60)):
        assert policy.select([deepcopy(c)],args,[],Quality(),[])==[c]
    c=example()
    c["branch"]="long"
    c["plan"]=dict(m[2],spread_risk=0.1)
    original,=policy.select([deepcopy(c)],args,[],Quality(),[])
    assert original["events"][-1]["state"]=="qualified"
    c["discovery"]="box_break"
    monkeypatch.setattr(policy,"held_break",lambda *a:True)
    extra,=policy.select([deepcopy(c)],args,[],Quality(),[])
    assert extra["events"][-1]["reason"]=="INSUFFICIENT_ENTRY_SUPPORT"


def test_prediction_veto_is_causal_and_price_independent():
    target=(0,)*9
    rows=[policy.Observation(str(DAY-timedelta(days=i+1)),0,1,
              target if i<32 else (1,)*9,True,i>=32) for i in range(100)]
    decision=policy.predict(rows,target,DAY)
    assert decision["continuation"]["weak"]
    assert not decision["liquidity"]["weak"]
    assert 0<=decision["entry_score"]<=1


def test_phase7_is_read_only(client):
    path="/api/midnight-continuation/AUDUSD/2024-01-09/adaptive"
    assert client.get(path).status_code==422
    assert client.post(path+"?run=test",json={"kind":"paper"}).status_code==405
    assert client.post(path.replace("-continuation","")+"?policy=continuation",
                       json={"kind":"paper","at":DECISION,"case":"a"*20}).status_code==422
