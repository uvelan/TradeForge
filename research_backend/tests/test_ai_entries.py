import numpy as np
import pandas as pd
import pytest

from scripts import ai_entries as entries
from scripts.ai_risk import book
from scripts.ai_selector import rank, calibrate
from scripts.ai_session_check import earlier_close, CLOSE


def test_silver_does_not_use_open_minute_or_future_peer_prices(monkeypatch):
    def history(root,index,symbol):
        px=np.ones(64)*10000
        px[60]=10020 if symbol=='XAUUSD' else 10030
        px[61:]=root
        return np.arange(64),dict(bid_close=px,ask_close=px)
    monkeypatch.setattr(entries,'history',history)
    sample=pd.DataFrame(dict(symbol=[0,0],minute=[61,61],buy=[True,False]))
    other=sample.copy()
    entries.relative(sample,1,None,['XAGUSD'])
    entries.relative(other,20000,None,['XAGUSD'])
    pd.testing.assert_frame_equal(sample,other)
    assert sample.peer15.tolist()==pytest.approx([20,-20])
    assert sample.relative60.tolist()==pytest.approx([10,-10])


def test_fx_peer_sign_and_no_backfill(monkeypatch):
    def history(root,index,symbol):
        px=np.ones(62)*10000
        px[60]=10030 if symbol=='EURUSD' else 9980
        return np.arange(62),dict(bid_close=px,ask_close=px)
    monkeypatch.setattr(entries,'history',history)
    rows=pd.DataFrame(dict(symbol=[0,1,0],minute=[61,61,60],buy=True))
    entries.relative(rows,None,None,['EURUSD','USDJPY'])
    assert rows.peer60.iloc[:2].tolist()==pytest.approx([20,-30])
    assert rows.relative15.iloc[:2].tolist()==pytest.approx([10,10])
    assert np.isnan(rows.peer60.iloc[-1])


def test_fx_rank_groups_and_monotone_conversion():
    order,sizes=entries.grouped(np.array([8,2,8,5,5,8]))
    assert order.tolist()==[1,3,4,0,2,5]
    assert sizes.tolist()==[1,2,3]
    x=np.arange(10.)
    mapping=entries.mapping(entries.FOREX,None,x,x)
    assert np.all(np.diff(entries.payoff(x,entries.FOREX,mapping))>0)
    assert entries.mapping(entries.FOREX,None,-x,x)['slope']==0.


def test_silver_class_means_come_from_training_net_returns():
    y=np.array([-1.,-.5,0.,.25,.5,2.])
    conversion=entries.mapping(entries.SILVER,y,None,None)
    assert conversion['centers']==[-1.,-.5,0.,.375,2.]
    prob=np.array([[.2,0,0,0,.8]])
    assert entries.payoff(prob,entries.SILVER,conversion)[0]==pytest.approx(1.4)


def test_net_heads_do_not_charge_spread_again():
    class Head:
        def feature_name(self):
            return ['symbol']
        def predict(self,x,num_threads):
            return np.full(len(x),.5)
    frame=pd.DataFrame([dict(minute=1,symbol=0,idx=1,buy=True,strategy=0,pair=0,distance=100,
                             regime=0,spread_r=.08,cost_r=.1)])
    for key in ('net_r','net_bps','reason','tie','held'):
        frame[key+'0']=frame[key+'1']=0
    entry=dict(kind=entries.FOREX,heads=[dict(slope=.5,intercept=-.05)]*2)
    assert rank(Head(),None,frame,stable=True,entry=entry).score.iloc[0]==pytest.approx(.2)


def test_gold_limits_one_entry_per_day_and_two_r_weekly_loss():
    times=np.array([4,4,5,6,11])*1440+[0,200,0,0,0]
    rows=pd.DataFrame(dict(minute=times,score=1,symbol=0,net_r=-1.,reason=1,held=1))
    got=book(rows,0,stable=True,gold=True)
    assert (got.minute//1440).tolist()==[4,5,11]
    rows.score=-.1
    cutoff,passed,_=calibrate(rows,True,first_day=4,reference=rows,mode=entries.GOLD)
    assert not passed and cutoff==0


@pytest.mark.parametrize('buy',[True,False])
def test_session_sensitivity_uses_executable_quote_and_rejects_gaps(buy):
    trades=pd.DataFrame([dict(minute=CLOSE-1,held=5,idx=0,buy=buy,distance=1000,
                              net_r=0.,stress_r=np.nan,priced=False,entry=np.nan,risk=np.nan,exit=np.nan)])
    data=dict(bid_open=np.array([100000,100300]),ask_open=np.array([100020,100320]))
    out=earlier_close(trades,'XAGUSD',np.array([CLOSE-1,CLOSE]),data)
    assert out.priced.all() and out.early_close.all()
    assert out.exit.iloc[0]==(100200 if buy else 100420)
    assert out.stress_r.iloc[0]<out.net_r.iloc[0]
    assert out.net_r.iloc[0]==pytest.approx((80 if buy else -520)/1100)
    missing=earlier_close(trades,'XAGUSD',np.array([CLOSE-1,CLOSE+1]),data)
    assert not missing.priced.any() and missing.net_r.isna().all()
