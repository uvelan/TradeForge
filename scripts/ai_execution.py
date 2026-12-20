"""Counterfactual intraday exits on executable Exness bid and ask candles."""
from dataclasses import dataclass
import numpy as np

REASONS = ('Time','Stop','Target','Protected','Gap')
HOLD = {1:30, 5:60, 15:120, 60:240, 240:360}
CUTOFF = 20*60+45


@dataclass(frozen=True)
class Costs:
    target_r: float = 2.
    slippage_ticks: float = 1.
    commission_usd_side: float = 0.

    def __post_init__(self):
        if not (1<=self.target_r<=5 and 0<=self.slippage_ticks<=20 and 0<=self.commission_usd_side<=100):
            raise ValueError('Invalid training risk or charges')


def point(symbol):
    # Internal prices use 1e-5. Stress one 0.01 move for gold, 0.001 for silver/JPY.
    return {'XAUUSD':1000,'XAGUSD':100,'USDJPY':100}.get(symbol,1)


def charges(symbol, mid, costs):
    lot = {'XAUUSD':100,'XAGUSD':5000}.get(symbol,100000)
    quote = mid if symbol.startswith('USD') else 100000.
    return costs.slippage_ticks*point(symbol), 2*costs.commission_usd_side*quote/lot


def levels(symbol, data, i, side, distance, costs):
    bid,ask = data['bid_open'][i],data['ask_open'][i]
    mid = (bid+ask)/2
    slip,fee = charges(symbol,mid,costs)
    entry = np.where(side>0,ask,bid)+side*slip
    risk = distance+slip+fee
    stop = entry-side*distance
    target = entry+side*np.ceil(costs.target_r*risk+slip+fee)
    return mid,entry,risk,stop,target,slip,fee


def simulate(symbol, time, data, i, side, distance, width, costs, protect):
    """Stops win intrabar ties. Ratchet only after the completed close. No retroactive fills."""
    mid,entry,risk,stop,target,slip,fee = levels(symbol,data,i,side,distance,costs)
    fee = np.broadcast_to(fee,mid.shape)
    original = stop.copy()
    expiry = np.minimum(time[i]+HOLD[width],time[i]//1440*1440+CUTOFF)
    if np.any(expiry<=time[i]):
        raise ValueError('Entry after intraday cutoff')
    live = np.arange(len(i))
    reason = np.zeros(len(i),dtype='int8')
    held = np.zeros(len(i),dtype='int32')
    price = np.empty(len(i))
    ties = np.zeros(len(i),dtype=bool)
    for step in range(HOLD[width]):
        if not len(live):
            break
        pos = np.minimum(i[live]+step,len(time)-1)
        sign = side[live]
        buy = sign>0
        gap = time[pos] != time[i[live]]+step
        opening = np.where(buy,data['bid_open'][pos],data['ask_open'][pos])
        close = np.where(buy,data['bid_close'][pos],data['ask_close'][pos])
        bad = np.where(buy,data['bid_low'][pos],data['ask_high'][pos])
        good = np.where(buy,data['bid_high'][pos],data['ask_low'][pos])
        s,t = stop[live],target[live]
        hit_s = sign*(bad-s)<=0
        hit_t = sign*(good-t)>=0
        # A known opening target has priority over a later adverse extreme.
        hit_s &= sign*(opening-t)<0
        ties[live] |= hit_s & hit_t & (sign*(opening-s)>0)
        done = hit_s | hit_t | gap | (time[pos]+1>=expiry[live])
        out = live[done]
        at_stop = np.where(sign*(opening-s)<0,opening,s)
        price[out] = np.where(gap,opening,np.where(hit_s,at_stop,np.where(hit_t,t,close)))[done]
        reason[out] = np.where(gap,4,np.where(hit_s,np.where(s==original[live],1,3),
                                               np.where(hit_t,2,0)))[done]
        held[out] = step+1
        if protect:
            after_costs = (close-entry[live])*sign-slip-fee[live]
            lock = np.where(after_costs>=1.5*risk[live],.5*risk[live],0)
            proposal = entry[live]+sign*np.ceil(lock+slip+fee[live])
            move = (after_costs>=risk[live]) & (sign*(proposal-s)>0)
            stop[live[move]] = proposal[move]
        live = live[~done]
    net = side*(price-entry)-slip-fee
    return dict(net_r=net/risk,net_bps=10000*net/mid,held=held,reason=reason,tie=ties,
                entry=entry,stop=original,target=target,exit=price-side*slip,
                risk=risk,slip_bps=20000*slip/mid,fee_bps=np.broadcast_to(10000*fee/mid,mid.shape))
