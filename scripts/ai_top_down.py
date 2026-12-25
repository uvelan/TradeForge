"""Causal intraday chart evidence for the v6 diagnostic paper runner."""
import numpy as np

from scripts.ai_execution import point
from scripts.ai_features import PAIRS, FRAMES

# (momentum, confirmation, trigger). The model must know the confirmation
# or momentum chart paired with this trigger at its original resolution.
PATHS = ((15, 5, 1), (60, 15, 1), (60, 15, 5), (240, 60, 5), (240, 60, 15))
POLICY = 'intraday-v2'


def pair_for(path):
    high, mid, low = path
    return next(i for i, (parent, width) in enumerate(PAIRS)
                if width == low and parent in (high, mid))


def label(path):
    return ' → '.join(FRAMES[n].upper() for n in path)


def bars(t, data, end, width, count):
    """Reject missing minutes rather than joining candles across an outage."""
    right = int(t.searchsorted(end))
    left = right-count*width
    if left < 0 or not np.array_equal(t[left:right], np.arange(end-count*width, end)):
        return None
    def series(k):
        return data['bid_'+k][left:right].reshape(count,width)
    return series('open')[:,0], series('high').max(1), series('low').min(1), series('close')[:,-1]


def momentum(candles):
    o,h,l,c = candles
    change = int(c[-1])-int(o[0])
    direction = 1 if change > 0 else -1
    scale = max(1., float((h-l).mean()))
    if (abs(change) < .5*scale or direction*(c[-1]-o[-1]) <= 0
            or np.count_nonzero(direction*(c-o)>0) < 2):
        return 0
    return change/scale


def areas(candles, sign):
    """Map both directions to rising prices. Return levels in signed price units."""
    o,h,l,c = (sign*a for a in candles)
    if sign < 0:
        h,l = l,h
    if c[-1] <= o[-1]:
        return []
    ceiling, support = int(h[:-1].max()), int(l[:-1].min())
    band = max(1, round(float((h[:-1]-l[:-1]).mean())*.15))
    areas = []
    if l[-1] > h[-3] and c[-2] > o[-2]:
        areas.append(('Fair value gap', int(h[-3]), int(l[-1])))
    if l[-1] < support < c[-1]:
        areas.append(('Sweep reclaim', support-band, support+band))
    if c[-1] > ceiling:
        areas.append(('Break retest', ceiling-band, ceiling+band))
    return areas


def inspect_path(t, data, minute, path):
    high, mid, low = path
    confirm = minute//mid*mid
    end = (confirm-mid)//high*high
    result = dict(path=list(path), momentum_end=end, state='DATA_GAP')
    higher = bars(t,data,end,high,3)
    if higher is None:
        return result
    strength = momentum(higher)
    if not strength:
        return dict(result,state='WAIT_MOMENTUM')
    sign = 1 if strength > 0 else -1
    result.update(buy=sign>0, momentum=round(strength,3))
    # Never use a simultaneous higher close to establish the original bias.
    current = minute//high*high
    if current > end:
        latest = bars(t,data,current,high,3)
        if latest is None:
            return result
        if sign*momentum(latest) <= 0:
            return dict(result,state='BIAS_LOST')
    middle = bars(t,data,confirm,mid,5)
    if middle is None:
        return result
    zones = areas(middle,sign)
    if not zones:
        return dict(result,state='WAIT_CONFIRMATION')
    result.update(confirmed=confirm, expires=confirm+mid)
    count = (minute-confirm)//low
    candles = bars(t,data,confirm+count*low,low,count) if count else None
    if count and candles is None:
        return result
    possibilities = []
    for kind, bottom, top in zones:
        a,b = sorted((bottom*sign,top*sign))
        row = dict(result,zone=kind,lower=a,upper=b,state='WAIT_RETEST')
        if count:
            for i,(o,h,l,c) in enumerate(zip(*candles),1):
                close = sign*int(c)
                if close < bottom:
                    row.update(state='INVALIDATED')
                    break
                if (min(sign*h,sign*l) <= top and close >= (bottom+top)/2
                        and close > sign*o):
                    trigger = confirm+i*low
                    row.update(trigger=trigger,state='READY' if trigger==minute else 'USED')
                    break
        possibilities.append(row)
    # A simultaneous overlap belongs to the nearest area, once per route.
    def priority(row):
        distance = abs(2*int(data['bid_close'][t.searchsorted(minute)-1])-row['lower']-row['upper'])
        return (['READY','WAIT_RETEST','USED','INVALIDATED'].index(row['state']), distance)
    return min(possibilities,key=priority)


def matches(setup, choice, minute):
    if not setup or setup.get('state') != 'READY':
        return False
    path = tuple(setup['path'])
    if path not in PATHS or pair_for(path) != choice['pair']:
        return False
    high, mid, low = path
    return (setup['symbol'] == choice['symbol'] and setup['buy'] == choice['buy']
            and setup['momentum_end'] == (minute//mid*mid-mid)//high*high
            and setup['confirmed'] == minute//mid*mid < minute == setup['trigger']
            and minute % low == 0 and minute < setup['expires'] == setup['confirmed']+mid
            and 0 < setup['lower'] <= setup['upper'])


def in_zone(setup, bid, ask):
    """Require both chart price and slipped executable price near the rejection."""
    if not setup or bid is None or ask is None or not 0 < bid <= ask:
        return False
    a,b = setup['lower'], setup['upper']
    slip = point(setup['symbol'])
    tolerance = max(slip,b-a)
    if setup['buy']:
        return 2*bid >= a+b and ask+slip <= b+tolerance
    return 2*ask <= a+b and bid-slip >= a-tolerance


def evaluate(history, quotes, minute):
    result = {}
    for symbol,(t,d) in history.items():
        routes = []
        q = quotes[symbol]
        for path in PATHS:
            setup = dict(inspect_path(t,d,minute,path),symbol=symbol)
            if setup['state']=='READY' and not in_zone(setup,q['bid'],q['ask']):
                setup.update(state='LEFT_ZONE')
            routes.append(setup)
        ready = [r for r in routes if r['state']=='READY']
        if len({r['buy'] for r in ready}) > 1:
            for r in ready:
                r.update(state='CONFLICT')
        result[symbol] = routes
    return result
