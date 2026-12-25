"""Causal EUR/USD London target-first forecasts using completed same-feed sessions."""
from datetime import UTC, date, datetime, timedelta

import numpy as np

from scripts import ai_reversal as rev

NEIGHBORS = 100
WINDOW = timedelta(days=365)
MINUTE = rev.MINUTE


def nearest(features, query):
    """Robust L1 distance. Fit scale on earlier feature vectors only."""
    lower, upper = np.percentile(features, [25, 75], axis=0)
    width = upper-lower
    distance = (np.abs(features-query)/np.where(width>0, width, 1.)).mean(axis=1)
    return np.argsort(distance, kind='stable')[:NEIGHBORS]


def movements(stream, at, trigger=None):
    t,b,a=stream
    stamps=at-np.arange(10,-1,-1)*MINUTE
    idx=t.searchsorted(stamps,side='right')-1
    if idx[0]<0 or np.any(stamps[:-1]-t[idx[:-1]]>MINUTE):
        return None
    if trigger is None and at-t[idx[-1]]>rev.FRESH:
        return None
    if np.any(np.diff(t[idx[0]:idx[-1]+1],append=at)>MINUTE):
        return None
    mid=(b[idx]+a[idx])/2
    bid,ask=trigger if trigger is not None else (int(b[idx[-1]]),int(a[idx[-1]]))
    mid[-1]=(bid+ask)/2
    return np.diff(mid),ask-bid


def conditions(primary,peer,at,trigger=None):
    eur=movements(primary,at,trigger)
    gbp=movements(peer,at)
    if eur is None or gbp is None:
        return None
    e,spread=eur
    g,_=gbp
    return np.array([e[-1],e[-5:].sum(),e.sum(),g[-5:].sum(),g.sum(),
                     np.linalg.norm(e),np.linalg.norm(g),
                     e.sum()/max(1.,np.abs(e).sum()),spread])


def offsets(signal):
    day=datetime.fromtimestamp(signal['signal_ms']/1000,UTC).date()
    start=rev.hours(day)[0]*MINUTE
    return day,signal['signal_ms']-start,rev.deadline_ms(signal)-start


def geometry(row,bid,ask):
    side=row['side']
    entry,risk,_,needed=rev.plan(row,bid,ask)
    mark=bid if side==1 else ask
    # Compare changes in executable liquidation prices. Transfer the proposed
    # trade's point distances and friction, never the future price level.
    buffer=side*(mark-row['stop'])
    cost=side*(entry-mark)+rev.SLIP
    _,fee=rev.charges(rev.SYMBOL,entry,rev.Costs(rev.TARGET,2,3.5))
    return side,needed,buffer,risk,cost,2*rev.SLIP+fee


def outcome(stream,at,deadline,levels):
    t,b,a=stream
    first=int(t.searchsorted(at,side='right'))-1
    last=int(t.searchsorted(deadline))
    if (first<0 or last>=len(t) or at-t[first]>rev.FRESH
            or np.any(np.diff(t[first:last+1])>MINUTE)):
        return None
    side,needed,buffer,risk,cost,stress=levels
    mark=b if side==1 else a
    path=side*(mark[first:last+1]-mark[first])
    events=np.flatnonzero((path>=needed)|(path<=-buffer))
    move=int(path[events[0]]) if len(events) else int(path[-1])
    hit,stopped=move>=needed,move<=-buffer
    net=rev.TARGET if hit else (move-cost)/risk
    return int(hit),int(stopped),net-stress/risk


def summarize(outcomes):
    hits,stops,net=np.asarray(outcomes).sum(axis=0)
    # Each full target pays 3R. Time exits and stop slippage also contribute
    # to the separate stressed expectation check.
    return dict(history_count=len(outcomes),history_hits=int(hits),history_stops=int(stops),
                history_rate=float(hits/len(outcomes)),history_stress=float(net/len(outcomes)))


def veto(stats):
    if stats['history_count']<NEIGHBORS:
        return 'SHORT_HISTORY'
    if rev.TARGET*stats['history_hits']<=stats['history_stops']:
        return 'LOW_PERSISTENCE'
    if stats['history_stress']<=0:
        return 'HISTORY_COST'
    return None


class History:
    """One snapshot per date, aligned to the project's DST-aware London clock."""

    def __init__(self):
        self.days={}

    def add(self,day,streams):
        if day.weekday()>=5:
            return
        start=rev.hours(day)[0]*MINUTE
        def compact(q,hours):
            t,b,a=q
            i,j=t.searchsorted([start-MINUTE,start+hours*rev.HOUR+MINUTE])
            return ((t[i:j]-start).astype('int32'),b[i:j].astype('int32'),a[i:j].astype('int32'))
        self.days[day]=(compact(streams[0],4),compact(streams[1],3))
        for old in list(self.days):
            if old<day-WINDOW:
                del self.days[old]

    def decide(self,row,primary,peer):
        # Also evaluate pace vetoes for comparison, without overriding the veto.
        if 'required_pace' not in row:
            return row
        day,at,deadline=offsets(row)
        quote=row['signal_bid'],row['signal_ask']
        query=conditions(primary,peer,row['signal_ms'],quote)
        levels=geometry(row,*quote)
        dates,features,labels=[],[],[]
        if query is not None:
            for d in sorted(self.days,reverse=True):
                if not day-WINDOW<=d<day:
                    continue
                eur,gbp=self.days[d]
                x=conditions(eur,gbp,at)
                if x is None:
                    continue
                y=outcome(eur,at,deadline,levels)
                if y is not None:
                    dates.append(d)
                    features.append(x)
                    labels.append(y)
        result=dict(row,history_pool=len(dates),history_count=0)
        if len(dates)>=NEIGHBORS:
            indices=nearest(np.asarray(features),query)
            stats=summarize([labels[i] for i in indices])
            result.update(stats,history_days=[str(dates[i]) for i in indices],
                          clock_rate=sum(y[0] for y in labels)/len(labels))
            reason=veto(stats)
        else:
            reason='SHORT_HISTORY' if query is not None else 'HISTORY_GAP'
        result['history_verdict']=reason or 'SUPPORTED'
        if row['state']=='SIGNAL' and reason:
            result.update(state='REJECTED',filter=reason)
        return result

    def recheck(self,row,filled,bid,ask):
        """Use the frozen neighbors at the new fill geometry and remaining time."""
        day,at,deadline=offsets(row)
        at+=filled-row['signal_ms']
        levels=geometry(row,bid,ask)
        matches=[date.fromisoformat(s) for s in row['history_days']]
        if len(set(matches))!=NEIGHBORS or len(matches)!=NEIGHBORS:
            return 'SHORT_HISTORY'
        labels=[]
        for d in matches:
            if not day-WINDOW<=d<day or d not in self.days:
                return 'SHORT_HISTORY'
            y=outcome(self.days[d][0],at,deadline,levels)
            if y is None:
                return 'HISTORY_GAP'
            labels.append(y)
        return veto(summarize(labels))
