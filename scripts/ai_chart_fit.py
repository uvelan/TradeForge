"""Walk-forward challenger trained only on aligned three-chart opportunities."""
import numpy as np
import pandas as pd

from scripts import ai_cost_fit as cost, ai_entries as entries, ai_top_down as charts
from scripts.ai_execution import point
from scripts.ai_features import history
from scripts.ai_opportunities import bars

PENALIZE_GAPS = True
LEARNERS = (('structure',0), ('structure',1))
ZONES = ('Break retest','Sweep reclaim','Fair value gap')
FEATURES = ['momentum','delay','band_bps','extension','is_break','is_sweep','is_gap']
ROUTES = ['route_'+str(i) for i in range(len(charts.PATHS))]


def possible(t,d,slip,path,frames):
    """Cheap necessary conditions only. Always recheck with the live policy."""
    _,mid,low = path
    end,o,h,l,c,_,_ = frames[mid]
    if len(end)<5:
        return
    at,start,high,low_price,close,_,_ = frames[low]
    i = t.searchsorted(at)
    j = end.searchsorted(at,side='right')-1
    keep = (j>=4)&(at%mid!=0)&(i<len(t))
    i,j,at,start,high,low_price,close = (x[keep] for x in (i,j,at,start,high,low_price,close))
    bid,ask = d['bid_open'][i],d['ask_open'][i]
    span = np.lib.stride_tricks.sliding_window_view(h-l,4).mean(axis=1)
    tolerance = np.maximum(1,np.rint(span*.15))
    for side in (1,-1):
        top,bottom = (h,l) if side==1 else (-l,-h)
        ceiling = np.lib.stride_tricks.sliding_window_view(top,4).max(axis=1)[j-4]
        support = np.lib.stride_tricks.sliding_window_view(bottom,4).min(axis=1)[j-4]
        band = tolerance[j-4]
        aligned = (side*(c[j]-o[j])>0)&(side*(close-start)>0)&(at==t[i])
        touch = low_price if side==1 else -high
        near,far = (bid,ask+slip) if side==1 else (-ask,-bid+slip)
        def hits(a,b):
            return ((touch<=b)&(2*side*close>=a+b)&(2*near>=a+b)&(far<=b+np.maximum(slip,b-a)))
        valid = ((side*c[j]>ceiling)&hits(ceiling-band,ceiling+band)
                 | (bottom[j]<support)&(side*c[j]>support)&hits(support-band,support+band)
                 | (bottom[j]>top[j-2])&hits(top[j-2],bottom[j]))
        yield from i[aligned&valid]


def observations(symbol,t,d):
    records = []
    frames = {w:bars(t,d,w) for w in {w for _,mid,low in charts.PATHS for w in (mid,low)}}
    for route,path in enumerate(charts.PATHS):
        for i in possible(t,d,point(symbol),path,frames):
            minute = int(t[i])
            setup = dict(charts.inspect_path(t,d,minute,path),symbol=symbol)
            bid,ask = int(d['bid_open'][i]),int(d['ask_open'][i])
            if setup['state']!='READY' or not charts.in_zone(setup,bid,ask):
                continue
            width = setup['upper']-setup['lower']
            center = (setup['upper']+setup['lower'])/2
            records.append(dict(minute=minute, pair=charts.pair_for(path), buy=setup['buy'],
                                route=route, area=ZONES.index(setup['zone']),
                                momentum=abs(setup['momentum']), delay=(minute-setup['confirmed'])/path[1],
                                band_bps=10000*width/center, extension=abs((bid+ask)/2-center)/width))
    result = pd.DataFrame(records,columns=['minute','pair','buy','route','area',*FEATURES[:4]])
    # All paths count for the live directional veto, even without a model signal.
    return result.loc[result.groupby('minute').buy.transform('nunique')==1]


def enrich(root,index,rows,symbols):
    keep = []
    for j,symbol in enumerate(symbols):
        evidence = observations(symbol,*history(root,index,symbol))
        if evidence.empty:
            continue
        sample = rows.loc[rows.symbol==j]
        matched = sample.merge(evidence,on=['minute','pair','buy'],how='inner')
        keep.append(matched)
        print(symbol,len(evidence),'confirmations,',len(matched),'aligned signals',flush=True)
    if not keep:
        raise ValueError('No aligned training examples')
    return encode(pd.concat(keep,ignore_index=True))


def encode(frame):
    for i,key in enumerate(FEATURES[4:]):
        frame[key] = (frame.area==i).astype('int8')
    for i,key in enumerate(ROUTES):
        frame[key] = (frame.route==i).astype('int8')
    return frame.sort_values(['minute','symbol','pair','strategy','route']).reset_index(drop=True)


def fit(train,early,mode,method,exit_id,path):
    inputs = ['symbol','pair','strategy','buy','hour_sin','hour_cos','trend15','trend60',
              'trend240','vol_ratio','eff60','body','wick','speed','tick_ratio']+FEATURES+ROUTES
    if mode!=entries.GOLD:
        inputs += entries.RELATIVE
    return cost.train_head(train,early,mode,method,exit_id,path,inputs)


decisions = cost.decisions
