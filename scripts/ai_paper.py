"""Diagnostic paper book for frozen research models. No broker or account interfaces."""
from math import ceil, isfinite

from scripts import ai_risk, ai_top_down
from scripts.ai_execution import CUTOFF, HOLD, point
from scripts.ai_features import PAIRS
from scripts.ai_opportunities import FAMILIES

MINUTE = 60000
DAY = 1440 * MINUTE
FRESH = 10000
ACTIVE = ('PENDING', 'OPEN')


def session_fits(name, minute, pair):
    cutoff = 1195 if name in ('Gold', 'Silver') else CUTOFF
    return minute%1440 + HOLD[PAIRS[pair][1]] <= cutoff


def decide(name, choice, policy, floor, ledger, now, quote_ms, *, bid=None, ask=None):
    """Admit at most one diagnostic per model, with the v6 cost and exposure limits."""
    minute = now // MINUTE
    width = PAIRS[choice['pair']][1]
    expiry = minute + HOLD[width]
    row = dict(choice, model=name, decided_ms=now, quote_ms=quote_ms, expiry=expiry,
               cutoff=policy['cutoff'], floor=floor, eligible=policy['eligible'],
               strategy_name=FAMILIES[choice['strategy']], order_authority=False, diagnostic_only=True)
    if not 0 <= now-quote_ms <= FRESH or quote_ms//MINUTE != minute:
        state = 'STALE'
    elif not all(isfinite(x) for x in (choice['score'], floor, policy['cutoff'])):
        state = 'NO_EVIDENCE'
    elif choice['score'] < policy['cutoff']:
        state = 'BELOW_CUTOFF'
    elif choice['score'] <= floor:
        state = 'BELOW_FLOOR'
    elif not ai_top_down.matches(choice.get('setup'), choice, minute):
        state = 'NO_CONFIRMATION'
    elif not ai_top_down.in_zone(choice['setup'], bid, ask):
        state = 'LEFT_ZONE'
    elif not session_fits(name, minute, choice['pair']):
        state = 'SESSION_LIMIT'
    else:
        state = exposure_limit(name,ledger,now) or 'PENDING'
    return dict(row, state=state)


def exposure_limit(name,ledger,now):
    """Shared portfolio veto for a strategy's own chronological paper ledger."""
    day = now // DAY
    rules = ai_risk.GOLD_LIMITS if name == 'Gold' else ai_risk.STABLE_LIMITS
    records = [r for r in ledger if r['model'] == name]
    today = [r for r in records if r['decided_ms']//DAY == day]
    week = [r for r in records if (r['decided_ms']//DAY+3)//7 == (day+3)//7]
    last = next((r for r in reversed(records) if r.get('net_r') is not None), None)
    if any(r['state'] in ACTIVE for r in records):
        state = 'BUSY'
    elif any(r['state'] == 'UNPRICED' for r in today):
        state = 'GAP'
    elif sum(r.get('net_r') or 0 for r in today) <= -rules['daily_loss_r'] or (
            sum(r.get('net_r') or 0 for r in week) <= -rules['weekly_loss_r']):
        state = 'LOSS_LIMIT'
    elif sum('entry' in r for r in today) >= rules['daily_entries']:
        state = 'ENTRY_LIMIT'
    elif last and now < last['closed_ms'] + MINUTE*rules['loss_pause' if last['net_r'] < 0 else 'win_pause']:
        state = 'COOLDOWN'
    else:
        return None
    return state


def advance(p, ticks, now):
    """Ordered UTC ticks in 1e-5 units. Ignore quotes at or before the decision."""
    if p['state'] not in ACTIVE:
        return
    sign = 1 if p['buy'] else -1
    slip = point(p['symbol'])
    for ms, bid, ask in ticks:
        if ms <= p['decided_ms'] or ms > now:
            continue
        if not 0 < bid <= ask:
            raise ValueError('Bad paper quote')
        if p['state'] == 'PENDING':
            if (now-p['decided_ms'] > FRESH or ms//MINUTE != p['decided_ms']//MINUTE
                    or not ai_top_down.matches(p.get('setup'), p, ms//MINUTE)
                    or not ai_top_down.in_zone(p['setup'], bid, ask)
                    or ask-bid+2*slip > ai_risk.LIMITS['max_cost_r']*p['distance']):
                p.update(state='EXPIRED')
                return
            entry = (ask if p['buy'] else bid) + sign*slip
            risk = p['distance'] + slip
            p.update(state='OPEN', entry=entry, filled_ms=ms, risk=risk, last_ms=ms,
                     stop=entry-sign*p['distance'], target=entry+sign*(2*risk+slip))
        if ms-p['last_ms'] > MINUTE:
            p.update(state='UNPRICED', closed_ms=ms)
            return
        if ms//MINUTE > p['last_ms']//MINUTE and p['manage']:
            gain = sign*(p['mark']-p['entry'])-slip
            if gain >= p['risk']:
                lock = ceil(.5*p['risk']) if gain >= 1.5*p['risk'] else 0
                p['stop'] = sign*max(sign*p['stop'], sign*p['entry']+slip+lock)
        mark = bid if p['buy'] else ask
        p.update(last_ms=ms, mark=mark)
        if sign*(mark-p['stop']) <= 0:
            reason = 'PROTECTED' if sign*(p['stop']-p['entry']) >= 0 else 'STOP'
        elif sign*(mark-p['target']) >= 0:
            mark = p['target']
            reason = 'TARGET'
        elif ms >= p['expiry']*MINUTE:
            reason = 'TIME'
        else:
            continue
        price = mark-sign*slip
        p.update(state=reason, closed_ms=ms, exit=price, net_r=sign*(price-p['entry'])/p['risk'])
        return
    if p['state'] == 'PENDING' and now-p['decided_ms'] > FRESH:
        p.update(state='EXPIRED')
    elif p['state'] == 'OPEN' and now-p['last_ms'] > MINUTE:
        p.update(state='UNPRICED', closed_ms=now)
