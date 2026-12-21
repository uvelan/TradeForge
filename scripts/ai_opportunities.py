"""Generate research setups at the close of each trigger frame, never in an open bar."""
import numpy as np
import pandas as pd

from scripts.ai_execution import CUTOFF, HOLD, charges, point, simulate
from scripts.ai_features import FRAMES, PAIRS

PEERS = {'EURUSD':'GBPUSD','GBPUSD':'EURUSD','AUDUSD':'NZDUSD','NZDUSD':'AUDUSD',
         'USDCHF':'USDCAD','USDCAD':'USDCHF','USDJPY':'USDCHF','XAUUSD':'XAGUSD','XAGUSD':'XAUUSD'}
FAMILIES = ('Breakout','SMA trend','Pullback','Range fade','CRT reclaim','FVG',
            'Liquidity sweep','Structure shift','Order block','CISD','SMT','London breakout')
EXITS = ('Fixed','Protect')
CATEGORIES = ['symbol','pair','strategy','regime']
INPUTS = CATEGORIES+['buy','cost_r','spread_r','range_bps','body','trend','bias','position',
                     'parent_location','parent_vol','parent_age','speed','efficiency','tick_ratio',
                     'strength','wick','hour_sin','hour_cos','weekday','remaining','overlap']


def rolling(x,n,fn):
    return getattr(pd.Series(x).rolling(n),fn)().to_numpy()


def bars(time,d,w):
    anchor = 5760 if w==10080 else 0
    key = (time-anchor)//w
    a = np.r_[0,np.flatnonzero(np.diff(key))+1]
    b = np.r_[a[1:],len(time)]-1
    return ((key[a]+1)*w+anchor,d['bid_open'][a],np.maximum.reduceat(d['bid_high'],a),
            np.minimum.reduceat(d['bid_low'],a),d['bid_close'][b],
            np.add.reduceat(d['ticks'],a),b-a+1)


def divergence(end,high,low,peer):
    p,_,ph,pl,_,_,_ = peer
    k = np.searchsorted(p,end)
    k = np.minimum(len(p)-1,k)
    aligned = (p[k]==end)&(k>=8)&(p[np.maximum(k-8,0)]==np.roll(end,8))
    hi = np.roll(rolling(ph,8,'max'),1)[k]
    lo = np.roll(rolling(pl,8,'min'),1)[k]
    return aligned&(ph[k]<hi)&high,aligned&(pl[k]>lo)&low


def setups(child, parent, peer, width):
    end,o,h,l,c,ticks,length = child
    p,po,ph,pl,pc,_,_ = parent
    k = p.searchsorted(end,side='right')-1
    prev = np.roll(c,1)
    fast,slow = rolling(c,10,'mean'),rolling(c,30,'mean')
    hi = np.roll(rolling(h,8,'max'),1)
    lo = np.roll(rolling(l,8,'min'),1)
    high,low = h>hi,l<lo
    up,down = c>o,c<o
    parent_up = pc[k]>po[k]
    prior_up = np.roll(up,1)
    prior_down = np.roll(down,1)
    divergence_high,divergence_low = divergence(end,high,low,peer)
    london = (end%1440>=420)&(end%1440<600)
    def side(buy,sell):
        return buy.astype('int8')-sell.astype('int8')
    # Intraday adaptations, not substitutions for source-pinned Builder versions.
    signals = [
        side((c>hi)&up&parent_up,(c<lo)&down&~parent_up),
        side((fast>slow)&(np.roll(fast,1)<=np.roll(slow,1)),(fast<slow)&(np.roll(fast,1)>=np.roll(slow,1))),
        side((fast>slow)&(prev<fast)&(c>fast),(fast<slow)&(prev>fast)&(c<fast)),
        side((l<lo)&up&(c>lo),(h>hi)&down&(c<hi)),
        side((l<pl[k])&(c>pl[k])&(prev>=pl[k]),(h>ph[k])&(c<ph[k])&(prev<=ph[k])),
        side((l>np.roll(h,2))&prior_up,(h<np.roll(l,2))&prior_down),
        side(low&(c>lo)&(np.abs(lo-np.roll(rolling(l,20,'min'),1))<.2*(hi-lo)),
             high&(c<hi)&(np.abs(hi-np.roll(rolling(h,20,'max'),1))<.2*(hi-lo))),
        side((c>hi)&(fast<slow),(c<lo)&(fast>slow)),
        side(np.roll(down,2)&prior_up&(prev>np.roll(h,2))&(l<=np.roll(h,2))&up,
             np.roll(up,2)&prior_down&(prev<np.roll(l,2))&(h>=np.roll(l,2))&down),
        side(prior_down&(c>np.roll(o,1))&up,prior_up&(c<np.roll(o,1))&down),
        side(divergence_low&up,divergence_high&down),
        side(london&(c>hi)&up,london&(c<lo)&down)]
    eligible = ((np.arange(len(c))>=32)&(k>=8)&(length==width)&(end%1440<CUTOFF-14)
                &(end-np.roll(end,8)==8*width)&(end%1440>=width%1440))
    if width<=15:
        eligible &= rolling(length,9,'min')==width
    return np.array(signals),eligible,k,fast,slow,hi,lo


def horizon_distance(symbol,atr,width,minutes):
    """Scale the volatility budget by available trigger bars, bounded for short and long horizons."""
    multiple=np.clip(.65*np.sqrt(np.maximum(0,minutes)/width),1.,3.)
    return np.ceil(np.maximum(atr*multiple,point(symbol)*2))


def opportunities(symbol, symbol_id, pair, time, d, peer_time, peer_data, costs, validation_minute,
                  *, balanced=False, decision_minute=None, retests=None, trace=None):
    parent_width,width = PAIRS[pair]
    child = bars(time,d,width)
    parent = bars(time,d,parent_width)
    end,o,h,l,c,ticks,_ = child
    p,po,ph,pl,pc,_,_ = parent
    signals,ok,k,fast,slow,hi,lo = setups(child,parent,bars(peer_time,peer_data,width),width)
    if retests is not None:
        if not retests.index.is_unique or not retests.isin([-1,1]).all():
            raise ValueError('Expected one direction per confirmed retest')
        signals = retests.reindex(end,fill_value=0).to_numpy(dtype='int8')[None,:]
    atr = rolling(h-l,14,'mean')
    distance = np.ceil(np.maximum(atr*1.6,point(symbol)*2))
    if balanced:
        distance=horizon_distance(symbol,atr,width,np.minimum(HOLD[width],CUTOFF-end%1440))
    next_pos = np.minimum(time.searchsorted(end),len(time)-1)
    # Offline labels require a following bar. Forward scoring only consumes
    # the opening quote of the current minute and earlier completed bars.
    available = time[next_pos]==end
    if decision_minute is None:
        available &= next_pos<len(time)-1
    else:
        available &= (end==decision_minute)&(next_pos==len(time)-1)
    bid,ask = d['bid_open'][next_pos],d['ask_open'][next_pos]
    spread = ask-bid
    slip,fee = charges(symbol,(bid+ask)/2,costs)
    cost = spread+2*slip+fee
    if trace is not None and decision_minute is not None:
        pos = int(end.searchsorted(decision_minute))
        if pos==len(end) or not available[pos]:
            trace['filter']='MISSING_TRIGGER'
        elif not ok[pos] or end[pos]-p[k[pos]]>2*parent_width:
            trace['filter']='TRIGGER_HISTORY'
        elif not np.any(signals[:,pos]):
            trace['filter']='NO_PATTERN'
        elif not np.isfinite(atr[pos]) or atr[pos]<=0:
            trace['filter']='NO_VOLATILITY'
        elif cost[pos]>(.15 if balanced else .30)*distance[pos]:
            trace['filter']='COST_LIMIT'
        elif balanced and CUTOFF-end[pos]%1440<HOLD[width]/2:
            trace['filter']='SESSION_LIMIT'
    # Initial spread and charge budget are observable on the decision quote.
    ok &= available&(cost<=.30*distance)&(atr>0)&(end-p[k]<=2*parent_width)
    if balanced:
        ok &= (cost<=.15*distance)&(CUTOFF-end%1440>=HOLD[width]/2)
    # Keep all out-of-sample signals. Thin common training triggers independently of outcomes.
    rng = np.random.default_rng(300+symbol_id*10+pair)
    family,j = np.nonzero(signals*ok)
    # Family-major ordering interleaves each family's holdout with later
    # families' training rows. Only training rows may consume random draws.
    training=end[j]<validation_minute
    keep=~training
    keep[training]=rng.random(training.sum()) < {1:.08,5:.35}.get(width,1.)
    family,j = family[keep],j[keep]
    if not len(j):
        return None
    side = signals[family,j]
    if retests is not None:
        family = np.full_like(family,len(FAMILIES))
    m = k[j]
    pr = np.maximum(1,ph[m]-pl[m])
    size = np.maximum(1,h[j]-l[j])
    at = end[j]
    phase = 2*np.pi*(at%1440)/1440
    speed = atr[j]/np.maximum(1,rolling(h-l,60,'mean')[j])
    effort = rolling(np.abs(c-np.roll(c,1)),14,'sum')[j]
    efficiency = np.abs(c[j]-np.roll(c,14)[j])/np.maximum(1,effort)
    # Regime inputs are continuous as well as categorical. Fit the clusters on training data only.
    values = dict(symbol=symbol_id,pair=pair,strategy=family,buy=side>0,cost_r=cost[j]/distance[j],
                  spread_r=spread[j]/distance[j],range_bps=10000*atr[j]/c[j],
                  body=side*(c[j]-o[j])/size,trend=side*(fast[j]-slow[j])/atr[j],
                  bias=side*(pc[m]-po[m])/pr,position=side*(c[j]-lo[j])/np.maximum(hi[j]-lo[j],1),
                  parent_location=side*(c[j]-pc[m])/pr,parent_vol=pr/atr[j],
                  parent_age=(at-p[m])/parent_width,speed=speed,efficiency=efficiency,
                  tick_ratio=ticks[j]/np.maximum(1,rolling(ticks,20,'mean')[j]),
                  strength=side*(c[j]-np.roll(c,8)[j])/atr[j],
                  wick=np.where(side>0,np.minimum(c[j],o[j])-l[j],h[j]-np.maximum(c[j],o[j]))/size,
                  hour_sin=np.sin(phase),hour_cos=np.cos(phase),weekday=(at//1440+3)%7,
                  remaining=np.minimum(HOLD[width],CUTOFF-at%1440)/HOLD[width],
                  overlap=np.sum(signals!=0,axis=0)[j],minute=at,idx=next_pos[j],distance=distance[j])
    frame = pd.DataFrame(values)
    for col in frame.select_dtypes(include=['float64']):
        frame[col] = frame[col].astype('float32')
    return frame.dropna().reset_index(drop=True)


def outcomes(symbol,time,d,frame,width,costs,protect):
    return simulate(symbol,time,d,frame.idx.to_numpy(),np.where(frame.buy,1,-1),
                    frame.distance.to_numpy(),width,costs,protect)
