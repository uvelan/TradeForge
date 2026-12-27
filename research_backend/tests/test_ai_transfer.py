import numpy as np
import pandas as pd
import pytest

from scripts.ai_execution import Costs, levels, point
from scripts.ai_opportunities import horizon_distance
from scripts.ai_risk import four_period_check, evidence, current_tail
from scripts.ai_feed_replay import verify, FIRST, LAST, START_TEST, FEED, SYMBOLS, DAY
from scripts import ai_selector


def test_stability_requires_distributed_edge_and_ignores_optimistic_gap_values():
    df=pd.DataFrame(dict(minute=np.arange(80)*4*1440,reason=0,net_r=1.,extra_slip_r=.1))
    good=four_period_check(df,0)
    assert good['stable'] and good['score']>0
    df.loc[df.minute>=92*1440,'reason']=4
    assert not four_period_check(df,0)['stable']
    df.minute+=365*1440
    with pytest.raises(ValueError):
        four_period_check(df,0)


@pytest.mark.parametrize('balanced',[False,True])
def test_calibration_mean_uses_the_same_gap_loss_as_the_score(balanced):
    sample=pd.DataFrame(dict(minute=np.arange(4)*1440,score=.1,held=1,symbol=0,
                             net_r=[.5,9.,.5,.5],reason=[0,4,0,0],extra_slip_r=.01))
    reference=sample if balanced else None
    cutoff,passed,trials=ai_selector.calibrate(sample,True,first_day=0,reference=reference)
    assert not passed and len(trials)==4
    for trial in trials:
        assert trial['mean_r']==pytest.approx(.125)
        assert trial['mean_r']*trial['trades']==pytest.approx(sum(trial['blocks']))
    sample.loc[1,'net_r']=-8.
    assert ai_selector.calibrate(sample,True,first_day=0,reference=reference)==(cutoff,passed,trials)


def test_score_adjustments_exclude_current_and_future_days_with_overlapping_indices():
    df=pd.DataFrame(dict(minute=np.arange(18)*1440,pair=0,strategy=2,net_r=-.05,reason=0,score=.1))
    first=df.iloc[:14].copy()
    last=df.iloc[14:].reset_index(drop=True)
    before=evidence(last,first)
    last.net_r=2.
    after=evidence(last,first)
    assert before.loc[0,['score','floor']].equals(after.loc[0,['score','floor']])
    assert after.score.iloc[1]>before.score.iloc[1]
    assert before.floor.notna().all()
    assert current_tail(before).empty
    first.reason=4
    assert evidence(last,first).score.iloc[0]==pytest.approx(.1)


@pytest.mark.parametrize('symbol',['XAGUSD','XAUUSD','EURUSD','USDJPY'])
def test_horizon_scaling_and_default_reward_on_both_sides(symbol):
    tick=point(symbol)
    dist=horizon_distance(symbol,20*tick,5,np.array([5,500]))
    assert dist.tolist()==[20*tick,60*tick]
    data=dict(bid_open=np.full(2,10000*tick),ask_open=np.full(2,10002*tick))
    sides=np.array([1,-1])
    mid,entry,risk,stop,target,slip,fee=levels(symbol,data,np.arange(2),sides,dist,Costs())
    assert np.all((entry-mid)*sides==2*tick)
    assert np.all((entry-stop)*sides+slip+fee==risk)
    assert np.all((target-entry)*sides-slip-fee==2*risk)


def test_feed_replay_checks_date_range_source_and_missing_weeks():
    done=[dict(symbol=s,month=str(FIRST+7*n*DAY),feed=FEED)
          for s in SYMBOLS for n in range((LAST-FIRST).days//7+1)]
    index=dict(feed=FEED,done=done,total=len(done),errors=[],running=False,
               start=str(FIRST),end=str(LAST),test=str(START_TEST))
    verify(index)
    for change in [dict(feed='exness:standard'),dict(test=str(FIRST)),dict(done=done[:-1])]:
        with pytest.raises(ValueError):
            verify({**index,**change})


def test_stress_uses_original_risk_and_both_sides(monkeypatch):
    data=dict(bid_open=np.array([99999]),ask_open=np.array([100001]))
    monkeypatch.setattr(ai_selector.ft,'history',lambda *args:(None,data))
    result=dict(net_r=np.array([1.]),entry=100002,stop=99903,target=100203,exit=100102,
                risk=100,slip_bps=.2,fee_bps=0.)
    monkeypatch.setattr(ai_selector,'outcomes',lambda *args:result)
    df=pd.DataFrame([dict(symbol=0,idx=0,pair=0,manage=0,net_r=1.,net_bps=10.)])
    stress=ai_selector.ledger(None,None,['EURUSD'],df,Costs())
    assert stress==pytest.approx(9.1)
    assert df.stress_r.iloc[0]==pytest.approx(.91)
