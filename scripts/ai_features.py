"""Causal features on UTC quarter-hour decisions, with separately named forward outcomes."""
from datetime import date
from hashlib import sha256

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from scripts.ai_history import SYMBOLS, months

FEED = 'exness:standard'
PAIRS = ((15, 1), (60, 5), (240, 15), (1440, 60), (10080, 240))
FRAMES = {1:'m1',5:'m5',15:'m15',60:'h1',240:'h4',1440:'d1',10080:'w1'}
HORIZON = 15
LOOKBACK = 8
FIELDS = ('ticks','bid_open','bid_high','bid_low','bid_close','ask_open','ask_high','ask_low','ask_close')


def check_index(index,*,replication=False):
    if index['feed'] != FEED or index['running'] or index.get('interrupted') or index['errors']:
        raise ValueError('Complete the Exness archive sync before training')
    a,b = date.fromisoformat(index['start']),date.fromisoformat(index['end'])
    expected = {(sym,f'{m:%Y-%m}') for m in months(a,b) for sym in SYMBOLS}
    actual = {(r['symbol'],r['month']) for r in index['done']}
    if ((b-a).days < (730 if replication else 1824) or actual != expected
            or len(actual)!=len(index['done']) or index['total']!=len(actual)):
        raise ValueError('A complete monthly inventory is required')


def inventory_id(index):
    """Content identity independent of worker finish order and sync timestamps."""
    parts=sorted((r['symbol'],r['month'],r['sha256'],r['bars']) for r in index['done'])
    return index['feed'],index['start'],index['end'],parts


def history(root, index, symbol):
    blocks = []
    records = sorted((p for p in index['done'] if p['symbol']==symbol),key=lambda r:r['month'])
    for part in records:
        raw = (root/'minutes'/symbol/(part['month']+'.parquet')).read_bytes()
        if sha256(raw).hexdigest()!=part['sha256']:
            raise ValueError(f"Checksum mismatch for {symbol} {part['month']}")
        table = pq.read_table(pa.BufferReader(raw),columns=['time',*FIELDS])
        meta = table.schema.metadata or {}
        source=index.get('feed',FEED)
        if (source not in (FEED,'mt5:MetaQuotes-Demo') or meta.get(b'feed')!=source.encode()
                or meta.get(b'price_scale')!=b'100000'
                or table['time'].type!=pa.timestamp('ms',tz='UTC') or table.num_rows!=part['bars']
                or any(c.null_count for c in table.columns)):
            raise ValueError(f'Invalid minute schema for {symbol}')
        blocks.append(table)
    full = pa.concat_tables(blocks)
    ms = full['time'].cast(pa.int64()).to_numpy()
    if (np.any(ms%60000) or np.any(np.diff(ms)<=0)
            or ms[0]//86400000 < (date.fromisoformat(index['start'])-date(1970,1,1)).days
            or ms[-1]//86400000 > (date.fromisoformat(index['end'])-date(1970,1,1)).days):
        raise ValueError('Minute order or period mismatch')
    return ms//60000, {k:full[k].to_numpy() for k in FIELDS}


def frame_features(time, data, at, width):
    """Only use observed bars whose entire calendar bucket has ended before entry."""
    anchor = 4*1440 if width==10080 else 0  # Monday following the Unix epoch
    bucket = (time-anchor)//width
    starts = np.r_[0,np.flatnonzero(np.diff(bucket))+1]
    ends = np.r_[starts[1:],len(time)]-1
    close_at = (bucket[starts]+1)*width+anchor
    pos = np.searchsorted(close_at,at,side='right')-1
    if len(starts)<LOOKBACK:
        raise ValueError('Insufficient history for '+FRAMES[width])
    valid = pos>=LOOKBACK-1
    pos = np.maximum(pos,LOOKBACK-1)
    first = pos-LOOKBACK+1
    hi = np.maximum.reduceat(data['bid_high'],starts)
    lo = np.minimum.reduceat(data['bid_low'],starts)
    count = np.add.reduceat(data['ticks'],starts)
    opening, closing = data['bid_open'][starts],data['bid_close'][ends]
    latest = closing[pos]
    def rolling(values,func):
        return func(np.lib.stride_tricks.sliding_window_view(values,LOOKBACK)[first],axis=1)
    high, low = rolling(hi,np.max),rolling(lo,np.min)
    activity = rolling(count,np.mean)
    momentum = (latest/opening[first]-1)*10000
    fields = dict(body=(latest/opening[pos]-1)*10000, momentum=momentum,
                  range=(hi[pos]-lo[pos])/latest*10000,
                  position=(latest-low)/np.maximum(1,high-low),
                  volatility=rolling(hi-lo,np.mean)/latest*10000,
                  activity=count[pos]/np.maximum(1,activity),
                  coverage=(ends[pos]-starts[pos]+1)/width,
                  age=(at-time[ends[pos]]-1)/width)
    return {FRAMES[width]+'_'+key:v for key,v in fields.items()},valid


def features(time, data, at):
    x = {}
    valid = np.ones(len(at),dtype=bool)
    for width in FRAMES:
        values, ready = frame_features(time,data,at,width)
        x.update(values)
        valid &= ready
    for parent,child in PAIRS:
        a,b = FRAMES[parent],FRAMES[child]
        x[a+'_'+b+'_alignment'] = np.sign(x[a+'_momentum'])*np.sign(x[b+'_momentum'])
    phase = at%1440*(2*np.pi/1440)
    last = time.searchsorted(at)-1
    x.update(utc_sin=np.sin(phase),utc_cos=np.cos(phase),weekday=(at//1440+3)%7,
             spread_bps=10000*(data['ask_close'][last]-data['bid_close'][last])/data['bid_close'][last])
    return x,valid


def dataset(time, data):
    # Past and future each require 15 consecutive minute records. Keep the
    # exclusion count because future availability is unknown at decision time.
    i = np.flatnonzero(time%HORIZON==0)
    i = i[(i>=HORIZON)&(i+HORIZON<=len(time))]
    i = i[time[i]-time[i-HORIZON]==HORIZON]
    x, ready = features(time,data,time[i])
    filled = time[i+HORIZON-1]-time[i]==HORIZON-1
    select = ready & filled
    opening,closing = i[select],i[select]+HORIZON-1
    if not len(opening):
        raise ValueError('No complete observations')
    columns = {k:v[select].astype('float32') for k,v in x.items()}
    if not all(np.isfinite(v).all() for v in columns.values()):
        raise ValueError('Non-finite feature')
    bid,ask = data['bid_open'][opening],data['ask_open'][opening]
    exit_bid,exit_ask = data['bid_close'][closing],data['ask_close'][closing]
    columns.update(entry_minute=time[opening],up=(exit_bid+exit_ask>bid+ask).astype('int8'),
                   mid_bps=10000*((exit_bid+exit_ask)/(bid+ask)-1),
                   long_bps=10000*(exit_bid-ask)/ask,
                   short_bps=10000*(bid-exit_ask)/bid)
    return pa.table(columns),list(x),int(np.sum(ready & ~filled))
