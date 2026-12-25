"""Market-specific entry objectives for fixed and protected intraday trades."""
import numpy as np
import pandas as pd
import lightgbm as lgb

from scripts.ai_features import history
from scripts.ai_opportunities import CATEGORIES

GOLD='downside'
SILVER='distribution'
FOREX='ranking'
RELATIVE=['peer15','relative15','peer60','relative60']
EDGES=[-.95,-.25,.05,.75]


def kind(symbols):
    return {'XAUUSD':GOLD,'XAGUSD':SILVER}.get(symbols[0],FOREX)


def moves(time,quotes,horizon):
    """Index returns by the first instant at which both minute closes are known."""
    mid=(quotes['bid_close']+quotes['ask_close'])*.5
    prices=pd.Series(mid,index=time+1)
    earlier=prices.reindex(prices.index-horizon).to_numpy()
    return 10000*(prices/earlier-1)


def relative(frame,root,index,symbols):
    relative_moves(frame, symbols, lambda symbol: history(root,index,symbol))


def relative_moves(frame, symbols, quotes):
    """Compare silver with gold, or a currency with the other USD crosses."""
    mode=kind(symbols)
    if mode==GOLD:
        return
    peers=tuple(symbols)+('XAUUSD',) if mode==SILVER else symbols
    # Align all FX moves to appreciation against USD before comparing them.
    signs=np.array([-1 if s.startswith('USD') else 1 for s in peers])
    changes={15:[],60:[]}
    for symbol,sign in zip(peers,signs):
        time,data=quotes(symbol)
        for horizon,series in changes.items():
            series.append((sign*moves(time,data,horizon)).astype('float32'))
    for horizon,series in changes.items():
        table=pd.concat(series,axis=1)
        other=table.sum(axis=1,min_count=len(peers))
        for i,positions in frame.groupby('symbol').groups.items():
            sample=frame.loc[positions,['minute','buy']]
            own=table.iloc[:,i].reindex(sample.minute).to_numpy()
            peer=(other.reindex(sample.minute).to_numpy()-own)/(len(peers)-1)
            direction=np.where(sample.buy,1.,-1.)*signs[i]
            frame.loc[positions,'peer'+str(horizon)]=direction*peer
            frame.loc[positions,'relative'+str(horizon)]=direction*(own-peer)


def grouped(minutes):
    order=np.argsort(minutes,kind='stable')
    sizes=np.diff(np.r_[0,np.flatnonzero(np.diff(minutes[order]))+1,len(order)])
    return order,sizes


def mapping(mode,train,valid,predictions):
    if mode==SILVER:
        labels=np.digitize(train,EDGES)
        return dict(centers=[float(train[labels==i].mean()) if np.any(labels==i) else 0.
                             for i in range(len(EDGES)+1)])
    if mode==FOREX:
        # Map the ranking margin to expected net R on the early stopping period.
        # Shrink the slope and never reward a lower ranking.
        center=predictions.mean()
        x=predictions-center
        slope=max(0.,float(x@(valid-valid.mean())/(x@x+1.)))
        return dict(slope=slope,intercept=float(valid.mean()-center*slope))
    return {}


def payoff(raw,mode,conversion):
    if mode==SILVER:
        return raw@np.asarray(conversion['centers'])
    if mode==FOREX:
        return raw*conversion['slope']+conversion['intercept']
    return raw


def dataset(x,y,minutes,weights,features,mode,reference=None):
    group=None
    if mode==SILVER:
        y=np.digitize(y,EDGES)
    if mode==FOREX:
        order,group=grouped(minutes)
        y=np.digitize(y[order],[-.95,-.5,-.1,.1,.5,1.,1.9])
        x=x[order]
        if weights is not None:
            weights=weights[order]
    if mode==GOLD and weights is not None:
        weights=weights*(1+.15*np.clip(-y,0,1))
    return lgb.Dataset(x,label=y,group=group,weight=weights,feature_name=features,
                       categorical_feature=CATEGORIES,reference=reference)


def fit(mode,params,inputs,x,vx,rows,valid,weights,rounds,notify):
    settings=dict(params)
    if mode==SILVER:
        settings.update(objective='multiclass',metric='multi_logloss',num_class=len(EDGES)+1)
    if mode==FOREX:
        settings.update(objective='lambdarank',metric='ndcg',ndcg_eval_at=[1],label_gain=list(range(8)),
                        lambdarank_truncation_level=4)
    heads=[]
    entry=dict(kind=mode,heads=[])
    for i in range(2):
        key='net_r'+str(i)
        y=rows[key].to_numpy()
        vy=valid[key].to_numpy()
        train=dataset(x,y,rows.minute.to_numpy(),weights,inputs,mode)
        tune=dataset(vx,vy,valid.minute.to_numpy(),None,inputs,mode,train)
        def progress(env):
            if env.iteration%10==0:
                notify(stage=('Fitting fixed exits' if i==0 else 'Fitting protected exits'),
                       iteration=env.iteration+1,percent=54+15*i+int(15*env.iteration/rounds))
        head=lgb.train(settings,train,num_boost_round=rounds,valid_sets=[tune],
                       callbacks=[progress,lgb.early_stopping(20,verbose=False)])
        raw=head.predict(vx,num_threads=4)
        calibration=mapping(mode,y,vy,raw)
        entry['heads'].append(calibration)
        if i==0:
            loss=float(np.mean((payoff(raw,mode,calibration)-vy)**2))
        heads.append(head)
    return heads,entry,settings,loss
