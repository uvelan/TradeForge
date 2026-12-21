"""Same-feed H1 context repair only. Never write or interpolate M1 or ticks."""
from datetime import UTC, datetime

import numpy as np

from research_backend.app.three_candle_crt import MAX_GAP_MS
from scripts import ai_live_paper as live, ai_reversal as rev
from scripts.ai_history import ROOT, digest, save
from scripts.ai_replication import read


def native(mt,symbol,start,end,*,half=False):
    """Index closed demo candles by broker wall time for the London lookbacks."""
    left,right=(live.wall_label(datetime.fromtimestamp(m*60,UTC)) for m in (start,end))
    live.check_terminal(mt)
    rates=mt.copy_rates_range(symbol,mt.TIMEFRAME_M30 if half else mt.TIMEFRAME_H1,left,right)
    live.check_terminal(mt)
    if rates is None or not len(rates):
        raise RuntimeError('Missing broker H1 history')
    result={}
    for row in rates:
        stamp=int(row['time'])
        if stamp<left.timestamp() or stamp>=right.timestamp():
            continue
        values=[int(round(float(row[k])*100000)) for k in ('open','high','low','close')]
        o,h,l,c=values
        if stamp%(1800 if half else 3600) or not 0<l<=min(o,c)<=max(o,c)<=h or row['tick_volume']<=0:
            raise ValueError('Invalid H1')
        if str(stamp) in result:
            raise ValueError('Duplicate broker hour')
        result[str(stamp)]=values
    return result


def demo_cache(symbol,start,end,sources,*,half=False):
    frame='M30' if half else 'H1'
    path=ROOT/'reversals'/'demo-cache'/f'{symbol}-{frame}-{start}-{end}.json'
    receipt=path.with_suffix('.receipt')
    if not receipt.exists():
        import MetaTrader5 as mt
        if not mt.initialize(timeout=8000):
            raise RuntimeError('MT5 unavailable')
        try:
            rows=native(mt,symbol,start,end,half=half)
        finally:
            mt.shutdown()
        save(path,rows)
        save(receipt,dict(feed=live.FEED,symbol=symbol,start=start,end=end,sha256=digest(path)))
    sha=digest(path)
    if read(receipt)!=dict(feed=live.FEED,symbol=symbol,start=start,end=end,sha256=sha):
        raise ValueError('Unexpected demo H1 source')
    sources[path.name]=sha
    return read(path)


def by_utc(rows,hours):
    return {h:rows[key] for h in hours
            if (key:=str(int(live.wall_label(datetime.fromtimestamp(h*60,UTC)).timestamp()))) in rows}


def recover(stream,hour,native_bars):
    """A demo bar needs independent OHLC agreement. Exness uses audited raw ticks."""
    ms,bid,_=stream
    left=hour*rev.MINUTE
    right=left+rev.HOUR
    i,j=ms.searchsorted([left,right])
    if i==j:
        return None
    ticks=ms[i:j]
    p=bid[i:j]
    bar=tuple(map(int,(p[0],p.max(),p.min(),p[-1])))
    if native_bars is not None:
        return bar if bar==tuple(native_bars.get(hour,())) else None
    # Same gap ceiling as the project's tick-based H1/CRT builder.
    if np.diff(ticks,prepend=left,append=right).max()>MAX_GAP_MS:
        return None
    if len(np.unique((ticks-left)//(5*rev.MINUTE)))!=12:
        return None
    return bar


def confirmed_pair(halves,h,expected):
    if h not in halves or h+30 not in halves:
        return None
    a,b=halves[h],halves[h+30]
    result=(a[0],max(a[1],b[1]),min(a[2],b[2]),b[3])
    return result if result==tuple(expected) else None


def repair(stream,hours,broker_rows=None,half_rows=None):
    t,d=rev.minutes(stream)
    missing=[h for h in hours if t.searchsorted(h+60)-t.searchsorted(h)!=60]
    rates=by_utc(broker_rows,missing) if broker_rows is not None else None
    halves=by_utc(half_rows or {},(m for h in missing for m in (h,h+30)))
    restored={}
    coverage={}
    for h in missing:
        result=recover(stream,h,rates)
        if result is not None:
            restored[h]=result
            coverage[h]='native_match' if rates is not None else 'raw_ticks'
        elif t.searchsorted(h+60)==t.searchsorted(h):
            # Only replace a completely absent tick hour. Contradictory
            # observations remain blocked, even if two rate series agree.
            match=confirmed_pair(halves,h,(rates or {}).get(h,()))
            if match is not None:
                restored[h]=match
                coverage[h]='native_m30'
            else:
                coverage[h]='empty'
        else:
            coverage[h]='unverified'
    d['verified_h1']=restored
    return (t,d),coverage
