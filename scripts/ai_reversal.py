"""London EURUSD reversal. Shared causal detector for historical and forward ticks."""
from datetime import datetime
import numpy as np

from research_backend.app.crt_sessions import bounds, NY
from scripts import ai_risk
from scripts.ai_execution import Costs, HOLD, charges, point
from scripts.ai_paper import FRESH, MINUTE, session_fits
from scripts.ai_top_down import bars

SYMBOL, PEER = 'EURUSD','GBPUSD'
VERSION = 'london-reversal-2'
CANDIDATE = 'london-reversal-3'
STRUCTURE = 'london-reversal-4'
MOMENTUM = 'london-reversal-5'
PERSISTENCE = 'london-reversal-6'
DISCOVERY = 'london-reversal-7'
LOOKBACK = 12
TARGET = 3
SLIP = point(SYMBOL)
HOUR = 60*MINUTE


def minutes(stream):
    """Preserve actual tick order, including ties, and leave gaps empty."""
    ms,bid,ask=stream
    if not len(ms):
        return np.array([],dtype='int64'),{}
    t=ms//MINUTE
    first=np.r_[0,np.flatnonzero(np.diff(t))+1]
    last=np.r_[first[1:],len(t)]-1
    return t[first],dict(bid_open=bid[first],bid_close=bid[last],ask_close=ask[last],
                         bid_high=np.maximum.reduceat(bid,first),bid_low=np.minimum.reduceat(bid,first))


def hours(day):
    """Use the same New York wall-clock London window as the CRT studies."""
    start,end=bounds(day,'London')
    return range(start//60,end//60,60)


def hourly(history,start):
    t,d=history
    restored=d.get('verified_h1',{}).get(start)
    if restored is not None:
        return restored
    bar=bars(t,d,start+60,60,1)
    return None if bar is None else tuple(int(v[0]) for v in bar)


def context_reason(primary,peer,hour):
    """Explain an empty context without treating absent history as a market signal."""
    if bars(*primary,hour,60,1) is None:
        return 'INCOMPLETE_H1'
    for h in range(hour-60,hour-60*(LOOKBACK+1),-60):
        local=datetime.fromtimestamp(h*60,NY)
        if local.weekday()==6 and local.hour<17:
            return 'NO_FVG_AFTER_WEEKEND'
        if any(hourly(series,h) is None for series in (primary,peer)):
            return 'INCOMPLETE_H1'
    return 'NO_FVG'


def forecast_pair(primary,peer,side,primary_ref,peer_ref):
    """Freeze a directional comparison before observing any of the setup hour."""
    extreme=2 if side==1 else 1
    result=dict(expected_sweep=None,peer_boundary=int(peer[-1][extreme]))
    for name,bars3,reference in (('eur',primary,primary_ref),('gbp',peer,peer_ref)):
        widths=[int(h)-int(l) for _,h,l,_ in bars3]
        if len(widths)!=3 or min(widths)<=0:
            return result
        scale=sorted(widths)[1]
        close=int(bars3[-1][3])
        # Signed distance can be negative when the pair closed beyond the
        # old reference. A fresh raid of the prior hour is still mandatory.
        result[name+'_distance']=side*(close-int(reference))/scale
        result[name+'_move']=side*(close-int(bars3[0][0]))/scale
    distance=result['eur_distance']-result['gbp_distance']
    move=result['eur_move']-result['gbp_move']
    if distance<0 and move<0:
        result['expected_sweep']=SYMBOL
    elif distance>0 and move>0:
        result['expected_sweep']=PEER
    return result


def contexts(primary,peer,hour,*,legacy=False,structure=False,paired=False,wick=False):
    """Collect every intact gap, newest first. Stop at unverifiable history."""
    t,d=primary
    previous=bars(t,d,hour,60,1)
    if previous is None:
        return []
    right=int(t.searchsorted(hour))
    spreads=d['ask_close'][right-60:right]-d['bid_close'][right-60:right]
    found=[]
    recent=[]
    for h in range(hour-60,hour-60*(LOOKBACK+1),-60):
        pair=hourly(primary,h),hourly(peer,h)
        if None in pair:
            break
        recent.append(pair)
    for n in range(len(recent)-2):
        end=hour-n*60
        window,comparison=(np.asarray(v).T for v in zip(*reversed(recent[n:n+3])))
        o,h,l,c=window
        for side in (1,-1):
            if legacy and any(z['side']==side for z in found):
                continue
            high,low=(h,l) if side==1 else (-l,-h)
            bottom,top=int(high[0]),int(low[2])
            if top<=bottom or side*(c[1]-o[1])<=0:
                continue
            if any(side*bar[0][3]<bottom for bar in recent[:n]):
                continue
            extreme=2 if side==1 else 1
            other=1 if side==1 else 2
            lower,upper=sorted((side*bottom,side*top))
            found.append(dict(side=side,lower=lower,upper=upper,formed=end,
                             anchor=end-120,primary_ref=int(window[extreme][1]),
                             peer_ref=int(comparison[extreme][1]),
                             crt=int(previous[extreme][0]),opposite=int(previous[other][0]),
                             spreads=spreads))
    if paired:
        for zone in found:
            zone['peer_crt']=int(recent[0][1][2 if zone['side']==1 else 1])
    if wick:
        last=bars(t,d,hour,5,1)
        for zone in found:
            zone['prior_m5']=[int(v[0]) for v in last]
    if structure and found:
        primary3,peer3=zip(*reversed(recent[:3]))
        for zone in found:
            zone.update(forecast_pair(primary3,peer3,zone['side'],
                                      zone['primary_ref'],zone['peer_ref']))
    return found


def _wick_event(prices,previous,zone):
    """Locate the first crossing of a closed opposing M5 open in its next M5.

    The raid must precede that crossing. A prior break consumes the level.
    Only the tick prefix through the first crossing contributes to the event.
    """
    if previous is None or not len(prices):
        return None
    side=zone['side']
    level=side*previous[0]
    boundary=side*zone['crt']
    if level<=side*previous[3] or level<=boundary:
        return None
    crosses=np.flatnonzero(prices>level)
    if not len(crosses) or crosses[0]==0:
        return None
    k=int(crosses[0])
    prefix=prices[:k]
    a,b=sorted((side*zone['lower'],side*zone['upper']))
    raids=np.flatnonzero((prefix<boundary)&(prefix<=b)&(np.maximum.accumulate(prefix)>=a))
    if not len(raids):
        return None
    first=int(raids[0])
    inside=np.flatnonzero(prices[first:k+1]>boundary)
    lock=first+int(inside[0])
    low=int(prefix[:lock].min())
    # A spoiled wick never armed. It cannot retry this level, but the current
    # candle can still finish as a distinct opposing candle with its own open.
    if np.any(prefix[lock:]<=low-SLIP):
        return None
    return k,level,low,first


def approach(zone,hour,primary,peer,*,legacy=False,wick=False):
    """Use the first completed opposing M5 sweep. Never inspect a future peer low."""
    ms,bid,ask=primary
    start=hour*MINUTE
    side=zone['side']
    a,b=sorted((side*zone['lower'],side*zone['upper']))
    boundary=side*zone['crt']
    state=dict(zone,hour=hour,state='WAIT_SWEEP')
    prior=state.pop('spreads')
    previous=state.pop('prior_m5',None)
    limit=min(start+HOUR,int(ms[-1]))
    for left in range(start,start+HOUR,5*MINUTE):
        right=left+5*MINUTE
        if left>limit:
            break
        i,j=ms.searchsorted([left,right])
        if wick:
            prices=side*bid[i:j]
            event=_wick_event(prices,previous,zone)
            if event is not None:
                offset,level,low,raid=event
                k=i+offset
                if (ms[i]-left>MINUTE or
                        len(np.unique(ms[i:k+1]//MINUTE))!=(ms[k]-left)//MINUTE+1):
                    return dict(state,state='DATA_GAP')
                state.update(level=side*level,stop=side*(low-SLIP),sweep_ms=left,
                             raid_ms=int(ms[i+raid]),armed_ms=int(ms[k]),origin_ms=left-5*MINUTE,wick=True)
                return _at_break(state,zone,primary,peer,prior,k,low)
        if right>limit:
            break
        if i==j or len(np.unique(ms[i:j]//MINUTE))!=5:
            return dict(state,state='DATA_GAP')
        if wick:
            previous=(int(bid[i]),int(bid[i:j].max()),int(bid[i:j].min()),int(bid[j-1]))
        prices=side*bid[i:j]
        low=int(prices.min())
        if not (low<boundary and (not legacy or prices[-1]<boundary) and prices[0]>prices[-1]
                and low<=b and prices.max()>=a):
            continue
        # The origin is the open of the opposing sweep candle, known by its close.
        level=int(prices[0])
        stop=low-SLIP
        state.update(level=side*level,stop=side*stop,sweep_ms=left,
                     armed_ms=right,state='WAIT_CISD')
        last=int(ms.searchsorted(start+HOUR))
        trigger=side*bid[j:last]
        if not legacy and prices[-1]<=boundary:
            # Before the first reclaim the raid can still extend. Lock its
            # extreme at reclaim, never widen a stop after confirmation.
            reclaim=np.flatnonzero(trigger>min(boundary,level))
            if not len(reclaim):
                if len(trigger):
                    state['stop']=side*min(stop,int(trigger.min())-SLIP)
                return state
            initial=trigger[:int(reclaim[0])]
            if len(initial):
                low=min(low,int(initial.min()))
                stop=low-SLIP
                state['stop']=side*stop
        events=np.flatnonzero((trigger>level)|(trigger<=stop))
        if not len(events):
            return state
        k=j+int(events[0])
        return _at_break(state,zone,primary,peer,prior,k,low)
    return state


def _at_break(state,zone,primary,peer,prior,k,low):
    ms,bid,ask=primary
    pm,pb,_=peer
    hour,side=state['hour'],state['side']
    start=hour*MINUTE
    boundary=side*zone['crt']
    stop=side*state['stop']
    at=int(ms[k])
    state.update(signal_ms=at)
    if side*bid[k]<=stop or not boundary<side*bid[k]<side*zone['opposite']:
        return dict(state,state='INVALIDATED',filter='STOP_BEFORE_BREAK'
                    if side*bid[k]<=stop else 'OUTSIDE_RANGE')
    # Both hourly extremes are measured only through the break, incl. earlier M5s.
    x=int(ms.searchsorted(start))
    u,v=pm.searchsorted([start,at+1])
    if (u==v or at-pm[v-1]>FRESH or pm[u]-start>MINUTE
            or np.any(np.diff(pm[u:v])>MINUTE) or np.any(np.diff(ms[x:k+1])>MINUTE)):
        return dict(state,state='DATA_GAP')
    primary_extreme=int((side*bid[x:k+1]).min())
    peer_extreme=int((side*pb[u:v]).min())
    state.update(primary_extreme=side*primary_extreme,peer_extreme=side*peer_extreme)
    if primary_extreme<low:
        return dict(state,state='INVALIDATED',filter='EARLIER_EXTREME')
    divergent=(primary_extreme-side*zone['primary_ref'])*(peer_extreme-side*zone['peer_ref'])<0
    if 'peer_crt' in zone:
        # Prefer the original FVG reference. Never mix references across hours.
        if divergent:
            state.update(smt_source='DISPLACEMENT')
        elif primary_extreme<boundary and peer_extreme>side*zone['peer_crt']:
            state.update(smt_source='PRIOR_H1',primary_ref=zone['crt'],peer_ref=zone['peer_crt'])
            divergent=True
    if not divergent:
        return dict(state,state='NO_SMT')
    if not session_fits('Forex',at//MINUTE,1):
        return dict(state,state='SESSION_LIMIT')
    # Same 60 completed minutes used by the momentum spread check.
    n=(at-start)//MINUTE
    closing=ms.searchsorted(start+np.arange(1,n+1)*MINUTE)-1
    trailing=np.r_[prior[n:],ask[closing]-bid[closing]]
    state.update(signal_bid=int(bid[k]),signal_ask=int(ask[k]),
                 prior_spread=float(trailing.mean()))
    return dict(state,state=cost_check(state,int(bid[k]),int(ask[k])) or 'SIGNAL')


def cost_check(signal,bid,ask):
    side=signal['side']
    entry=(ask if side==1 else bid)+side*SLIP
    distance=side*(entry-signal['stop'])
    if not 0<bid<=ask or side*(bid-signal['level'])<=0 or distance<=0:
        return 'INVALIDATED'
    if ask-bid+2*SLIP>ai_risk.LIMITS['max_cost_r']*distance:
        return 'COST_LIMIT'
    if ask-bid>1.75*max(1,signal['prior_spread']):
        return 'WIDE_SPREAD'
    return None


def inspect(zones,hour,primary,peer,*,legacy=False,wick=False):
    if not zones:
        return dict(hour=hour,state='NO_FVG')
    if not len(primary[0]) or not len(peer[0]):
        return dict(hour=hour,state='DATA_GAP')
    states=[approach(z,hour,primary,peer,legacy=legacy,wick=wick) for z in zones]
    if not legacy:
        # Commit when armed. Never use a later break or a favourable SMT
        # result to choose between zones touched by the same sweep.
        return min(states,key=lambda r:(r.get('armed_ms',float('inf')),-r['formed']))
    # A rejected first break consumes the attempt, including on replay/restart.
    return min(states,key=lambda r:(r.get('signal_ms',float('inf')),
                                    r.get('armed_ms',float('inf')),-r['formed']))


def entry_decision(row):
    """V3 only. Evaluate once, at the original first break, before any fill."""
    if row['state']!='SIGNAL':
        return row
    elapsed=row['signal_ms']-row['armed_ms']
    pause=elapsed//(5*MINUTE)
    side=row['side']
    eur=side*(row['primary_extreme']-row['primary_ref'])
    gbp=side*(row['peer_extreme']-row['peer_ref'])
    result=dict(row,post_sweep_m5=pause)
    if not eur<0<gbp:
        return dict(result,state='REJECTED',filter='GBP_LED_SMT' if gbp<0<eur else 'NO_SMT')
    if pause<1:
        return dict(result,state='REJECTED',filter='NO_M5_PAUSE')
    return result


def structure_decision(row,peer):
    """V4. Only the SMT role changes. Price, expiry and risk still belong to EURUSD."""
    if row['state']!='SIGNAL':
        return row
    side=row['side']
    at=row['signal_ms']
    pause=(at-row['armed_ms'])//(5*MINUTE)
    eur=side*(row['primary_extreme']-row['primary_ref'])
    gbp=side*(row['peer_extreme']-row['peer_ref'])
    actual=SYMBOL if eur<0<gbp else PEER if gbp<0<eur else None
    result=dict(row,post_sweep_m5=pause,actual_sweep=actual)
    def reject(reason):
        return dict(result,state='REJECTED',filter=reason)
    if not actual:
        return reject('NO_SMT')
    if pause<1:
        return reject('NO_M5_PAUSE')
    if row.get('expected_sweep') not in (SYMBOL,PEER):
        return reject('STRUCTURE_UNCLEAR')
    if actual!=row['expected_sweep']:
        return reject('SWEEP_MISMATCH')
    if actual==PEER:
        pm,pb,_=peer
        i=int(pm.searchsorted(at,side='right'))-1
        if i<0 or pm[i]<row['hour']*MINUTE or at-pm[i]>FRESH:
            return reject('DATA_GAP')
        boundary,low,bid=row['peer_boundary'],row['peer_extreme'],int(pb[i])
    else:
        boundary,low,bid=row['crt'],row['primary_extreme'],row['signal_bid']
    result.update(sweep_boundary=boundary,sweep_bid=bid)
    if side*(low-boundary)>=0:
        return reject('NO_FRESH_SWEEP')
    if side*(bid-boundary)<=0:
        return reject('NO_PAIR_RECLAIM')
    return result


def plan(signal,bid,ask):
    """Use identical price sides, costs and integer levels at break and fill."""
    side=signal['side']
    entry=(ask if side==1 else bid)+side*SLIP
    risk=side*(entry-signal['stop'])+SLIP
    target=entry+side*(TARGET*risk+SLIP)
    mark=bid if side==1 else ask
    return entry,risk,target,side*(target-mark)


def deadline_ms(signal):
    return (signal['signal_ms']//MINUTE+HOLD[5])*MINUTE


def momentum_decision(row,primary):
    """V5. Compare sustained trailing velocity with the cost-aware 3R pace.

    All speeds are signed in the proposed direction, in price points per minute.
    Use the actual triggering quote, even when later ticks share its timestamp.
    """
    if row['state']!='SIGNAL':
        return row
    ms,bid,ask=primary
    at=row['signal_ms']
    samples=at-np.arange(10,0,-1)*MINUTE
    idx=ms.searchsorted(samples,side='right')-1
    end=int(ms.searchsorted(at))
    if (idx[0]<0 or np.any(samples-ms[idx]>MINUTE)
            or np.any(np.diff(ms[idx[0]:end],append=at)>MINUTE)):
        return dict(row,state='REJECTED',filter='MOMENTUM_GAP')
    b,a=row['signal_bid'],row['signal_ask']
    mids=np.r_[bid[idx]+ask[idx],b+a]/2
    steps=row['side']*np.diff(mids)
    pace1=float(steps[-1])
    pace5=float(steps[-5:].mean())
    pace10=float(steps.mean())
    residual=float(steps[-5:].sum()-steps[-5:].max())
    _,_,target,needed=plan(row,b,a)
    minutes=(deadline_ms(row)-at)/MINUTE
    required=needed/minutes
    result=dict(row,pace1=pace1,pace5=pace5,pace10=pace10,residual_points=residual,
                break_target=target,needed_points=needed,required_pace=required,
                pace_ratio=min(pace5,pace10)/required)
    for veto,reason in ((pace5<required,'SLOW_5M'),(pace10<required,'SLOW_10M'),
                        (pace1<=0,'FADING_MOVE'),(residual<=0,'ONE_MINUTE_SPIKE')):
        if veto:
            return dict(result,state='REJECTED',filter=reason)
    return result


def simulate(signal,primary,*,history=None):
    """Isolated 3R simulation. Use a later executable tick, never a same-ms fill."""
    ms,bid,ask=primary
    at=signal['signal_ms']
    i=int(ms.searchsorted(max(at,signal.get('observed_ms',at)),side='right'))
    if i==len(ms):
        return dict(signal,state='PENDING')
    side=signal['side']
    veto=cost_check(signal,int(bid[i]),int(ask[i]))
    if ms[i]-at>FRESH or at//MINUTE!=ms[i]//MINUTE or veto:
        return dict(signal,state='EXPIRED',filter=veto or 'STALE')
    entry,risk,target,needed=plan(signal,int(bid[i]),int(ask[i]))
    filled=int(ms[i])
    deadline=deadline_ms(signal)
    if 'required_pace' in signal:
        required=needed*MINUTE/(deadline-filled)
        signal=dict(signal,fill_required_pace=required)
        if min(signal['pace5'],signal['pace10'])<required:
            return dict(signal,state='EXPIRED',filter='FILL_PACE')
    if 'history_verdict' in signal:
        if history is None or signal['history_verdict']!='SUPPORTED':
            return dict(signal,state='EXPIRED',filter='HISTORY_UNAVAILABLE')
        reason=history.recheck(signal,filled,int(bid[i]),int(ask[i]))
        if reason:
            return dict(signal,state='EXPIRED',filter='FILL_'+reason)
    result=dict(signal,state='OPEN',filled_ms=filled,entry=entry,risk=risk,target=target)
    j=min(len(ms),int(ms.searchsorted(deadline))+1)
    times=ms[i:j]
    mark=(bid if side==1 else ask)[i:j]
    gaps=np.diff(times,prepend=filled)>MINUTE
    stops=side*(mark-signal['stop'])<=0
    wins=side*(mark-target)>=0
    done=np.flatnonzero(gaps|stops|wins|(times>=deadline))
    if not len(done):
        return result
    k=int(done[0])
    end=int(times[k])
    reason=4 if gaps[k] else 1 if stops[k] else 2 if wins[k] else 0
    price=(target if reason==2 else int(mark[k]))-side*SLIP
    _,fee=charges(SYMBOL,entry,Costs(TARGET,2,3.5))
    return dict(result,state=('TIME','STOP','TARGET','PROTECTED','UNPRICED')[reason],
                reason=reason,closed_ms=end,exit=price if reason!=4 else None,
                net_r=side*(price-entry)/risk if reason!=4 else None,
                extra_slip_r=2*SLIP/risk,stress_cost=float(2*SLIP+fee)/risk,
                minute=at//MINUTE,held=(end+MINUTE-1)//MINUTE-at//MINUTE,symbol=0)
