"""Executable prices, model choice and temporal isolation in the research selector."""
import numpy as np
import pandas as pd
import pytest

from scripts.ai_execution import Costs, levels, simulate
from scripts.ai_selector import calibrate, select, classify
from scripts.ai_opportunities import setups, bars, FAMILIES, opportunities


def candles(n=400):
    q=np.full(n,100000,dtype=np.int64)
    data={side+'_'+key:q+(2 if side=='ask' else 0)
          for key in ('open','high','low','close') for side in ('bid','ask')}
    data['ticks']=np.full(n,15)
    return np.arange(n),data


def test_appending_future_candles_cannot_change_training_sample():
    t,d=candles(4000)
    close=100000+np.random.default_rng(12).integers(-40,41,size=len(t)).cumsum()
    for side,spread in [('ask',2),('bid',0)]:
        d[side+'_open']=np.r_[close[0],close[:-1]]+spread
        d[side+'_close']=close+spread
        d[side+'_high']=np.maximum(d[side+'_open'],close+spread)+10
        d[side+'_low']=np.minimum(d[side+'_open'],close+spread)-10
    def training(n):
        data={key:values[:n] for key,values in d.items()}
        rows=opportunities('EURUSD',0,0,t[:n],data,t[:n],data,Costs(),1500,balanced=True)
        return rows.loc[rows.minute<1500].reset_index(drop=True)
    original=training(2000)
    assert original.strategy.nunique()>2
    pd.testing.assert_frame_equal(original,training(4000))


def test_net_r_after_commission_slippage_and_spread_on_both_sides():
    t,d=candles()
    i=np.array([1,1])
    side=np.array([1,-1])
    risk=np.array([50,50])
    costs=Costs(2,1,3.5)
    _,entry,planned,stop,tp,slip,fee=levels('EURUSD',d,i,side,risk,costs)
    assert np.allclose(side*(tp-entry)-slip-fee,2*planned)
    assert np.allclose(side*(stop-entry)-slip-fee,-planned)
    d['bid_high'][2]=tp[0]
    d['ask_low'][2]=tp[1]
    result=simulate('EURUSD',t,d,i,side,risk,1,costs,False)
    assert np.allclose(result['net_r'],2)
    assert np.array_equal(result['reason'],[2,2])
    assert np.allclose(result['entry'],[100003,99999])
    assert Costs().target_r==2
    for r in (0,6,float('nan')):
        with pytest.raises(ValueError):
            Costs(r)


def test_ambiguity_and_protection_only_from_next_bar():
    t,d=candles()
    d['bid_high'][0]=100200
    d['bid_low'][0]=99800
    args=('USDCHF',t,d,np.array([0,2]),np.array([1,1]),np.array([50,50]),1,Costs(2,1,3.5))
    d['bid_close'][2]=d['bid_high'][2]=100070
    d['bid_open'][3]=100070
    d['bid_low'][3]=99980
    result=simulate(*args,True)
    assert result['reason'].tolist()==[1,3] and result['tie'].tolist()==[True,False]
    assert result['held'].tolist()==[1,2]
    assert result['net_r'][0]==pytest.approx(-1)
    assert result['net_r'][1]>=0


def test_discontinuity_is_marked_and_intraday_cutoff_applies():
    t,d=candles()
    t[5:]+=1
    args=(np.array([0]),np.array([1]),np.array([50]),1,Costs(),False)
    assert simulate('EURUSD',t,d,*args)['reason'][0]==4
    assert simulate('EURUSD',np.arange(len(t))+1240,d,*args)['held'][0]==5


def test_selection_respects_per_symbol_occupancy_and_validation_can_skip():
    examples=pd.DataFrame(dict(symbol=[0,0,1,0],minute=[10,11,12,25],held=[10,1,10,1],
                               score=[.2,.3,.4,.21],net_r=[-1.]*4))
    assert select(examples,.1).index.tolist()==[0,2,3]
    assert not calibrate(examples)[1]


def test_regimes_do_not_see_later_distribution():
    df=pd.DataFrame(dict(speed=np.tile([.5,.5,2,2],10),efficiency=np.tile([.1,.9,.1,.9],10)))
    train=df.index<32
    before=classify(df,train)
    df.loc[~train,'speed']=5000
    assert classify(df,train)==before
    assert set(df.regime[train])=={0,1,2,3}


def test_strategy_signals_are_causal_across_parent_and_peer():
    t,d=candles(1600)
    for key in ('open','low','high','close'):
        d['bid_'+key]+=np.arange(len(t))%17
    def signal():
        child=bars(t,d,5)
        return setups(child,bars(t,d,60),child,5)[0]
    a=signal()
    for k in d:
        d[k][901:]+=10000
    b=signal()
    assert len(a)==len(FAMILIES)
    assert np.array_equal(a[:,:180],b[:,:180])
