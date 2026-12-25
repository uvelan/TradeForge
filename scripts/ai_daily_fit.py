"""Causal daily regressions on grouped intraday setups for the walk-forward study."""
import numpy as np
import pandas as pd
from scripts import ai_risk as risk, ai_search as search

HORIZONS=(63,252)


def forecast(day,group,outcome,valid,horizon):
    """Shrink each trailing-window conditional mean towards zero. One vote per observed day."""
    # Rolling sufficient statistics use exclusive right edges, even for multiple
    # signals with identical entry times or a later exit on the same date.
    groups=int(group.max())+1
    shape=(int(day.max())+1,groups)
    index=day*groups+group
    def aggregate(values):
        return np.bincount(index[valid],weights=values[valid],minlength=shape[0]*groups).reshape(shape)
    n=aggregate(np.ones(len(day)))
    avg=aggregate(outcome)/np.maximum(1,n)
    def prior(values):
        prefix=np.vstack((np.zeros((1,groups)),np.cumsum(values,axis=0)))
        end=np.arange(shape[0])
        return prefix[end]-prefix[np.maximum(0,end-horizon)]
    count=prior(n>0)
    total=prior(avg)
    mean=total/(count+20.)
    var=np.maximum(0.,prior(avg*avg)/np.maximum(count,1)-(total/np.maximum(count,1))**2)
    lower=mean-.5*np.sqrt((var+.04)/(count+20.))
    return np.where(count>=10,lower,-np.inf)[day,group]


def contexts(frame):
    pair=frame.pair.to_numpy(dtype='int64')
    # Directional agreement uses only pre-entry candles. Group FX in a common
    # pool for setup skill, then condition on individual symbol and session.
    aligned=np.sign(frame.coherence.to_numpy()).astype('int64')+1
    setup=(pair*12+frame.strategy.to_numpy(dtype='int64'))*3+aligned
    session=(frame.minute.to_numpy()%1440)//360
    speed=(frame.speed.to_numpy()>=1).astype('int64')
    trend=(frame.efficiency.to_numpy()>=.4).astype('int64')
    regime=speed+2*trend
    context=((frame.symbol.to_numpy(dtype='int64')*5+pair)*4+session)*4+regime
    return setup,context,regime


def signals(rows,horizon):
    days=rows.minute.to_numpy(dtype='int64')//1440
    days=days-days.min()
    setup,context,regime=contexts(rows)
    cost=risk.friction(rows)
    forecasts=[]
    for exit_id in (0,1):
        valid=rows['reason'+str(exit_id)].to_numpy()!=4
        gross=rows['net_r'+str(exit_id)].to_numpy()+cost
        a=forecast(days,setup,gross,valid,horizon)
        b=forecast(days,context,gross,valid,horizon)
        forecasts.append(.5*a+.5*b-cost-rows.stress_cost.to_numpy())
    protected=forecasts[1]>forecasts[0]
    score=np.maximum(*forecasts)
    eligible=score>0
    view=rows.loc[eligible]
    keep=['minute','symbol','idx','buy','strategy','pair','distance','stress_cost','spread_ratio']
    out=view[keep].copy()
    out['manage']=protected[eligible].astype(int)
    out['score']=score[eligible]
    out['regime']=regime[eligible]
    out['extra_slip_r']=cost[eligible]-view.spread_r.to_numpy()/(1+.5*(view.cost_r-view.spread_r).to_numpy())
    for key in ('net_r','net_bps','reason','held','tie'):
        out[key]=np.where(out.manage,view[key+'1'],view[key+'0'])
    return out.sort_values(['minute','score','symbol'],ascending=[True,False,True],kind='stable')


def choose(history,start,gold):
    trials=[]
    for horizon,frame in history.items():
        if (frame.minute>=start*1440).any():
            raise ValueError('Daily validation has future rows')
        for group in search.PROFILES:
            valid=search.profile(frame,group)
            if valid.empty:
                continue
            for quantile in (.90,.99,.999):
                cutoff=float(valid.score.quantile(quantile))
                trades=risk.book(valid,cutoff,stable=True,gold=gold)
                trials.append(dict(days=horizon,profile=group,cutoff=cutoff,
                                   **search.measure(trades,start-365)))
    return (max(trials,key=search.quality) if trials else None),trials
