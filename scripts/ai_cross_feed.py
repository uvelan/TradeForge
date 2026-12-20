"""Separate MT5 history for a frozen-model transfer test. Never append it to the Exness archive."""
from datetime import UTC, date, datetime, time, timedelta
import json
from typing import NamedTuple
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from scripts.ai_history import ROOT, SYMBOLS, DAY, digest, save
from scripts.ai_index import candles
from scripts.midnight_archive import FEED, check_terminal, wall_label

BASE = ROOT/'replications'/'mt5-202606-202612'
FIRST = date(2026,5,31)
LAST = date(2026,12,18)
START_TEST = date(2026,8,1)


class Window(NamedTuple):
    base: Path
    first: date
    last: date
    test: date


LEGACY=Window(BASE,FIRST,LAST,START_TEST)
SPRING=Window(ROOT/'replications'/'mt5-202512-202605',date(2025,12,21),date(2026,5,29),date(2026,3,23))


def block(mt,symbol,sunday,base=BASE):
    folder=base/'minutes'/symbol
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'{sunday}.parquet'
    meta=path.with_suffix('.json')
    if path.exists() and meta.exists():
        old=json.loads(meta.read_bytes())
        if digest(path)==old['sha256'] and old['feed']==FEED and not old.get('missing'):
            return old
    # Begin after the Helsinki DST switch, before the Sunday market open.
    a=datetime.combine(sunday,time(6),UTC)
    b=datetime.combine(sunday+6*DAY,time(),UTC)
    left,right=wall_label(a),wall_label(b)
    if left-a!=right-b or b>datetime.now(UTC) or sunday.weekday()!=6:
        raise ValueError('Ambiguous or incomplete broker week')
    check_terminal(mt)
    q=mt.copy_ticks_range(symbol,left,right,mt.COPY_TICKS_ALL)
    check_terminal(mt)
    if q is None or not len(q):
        raise RuntimeError('No quotes '+str(mt.last_error()))
    ms=q['time_msc']-round((left-a).total_seconds()*1000)
    valid=(ms>=int(a.timestamp()*1000))&(ms<int(b.timestamp()*1000))
    ms=ms[valid]
    bid=np.rint(q['bid'][valid]*100000).astype('int64')
    ask=np.rint(q['ask'][valid]*100000).astype('int64')
    if not len(ms) or np.any(np.diff(ms)<0) or np.any(bid<=0) or np.any(ask<bid):
        raise ValueError('Invalid bid/ask stream')
    days=np.unique(ms//86400000)
    missing=[str(sunday+i*DAY) for i in range(1,6) if (sunday+i*DAY-date(1970,1,1)).days not in days]
    table=candles(ms,bid,ask,feed=FEED)
    tmp=path.with_suffix('.writing')
    pq.write_table(table,tmp,compression='zstd')
    with tmp.open('rb') as stream:
        if not table.equals(pq.read_table(stream)):
            raise ValueError('Invalid saved bars')
    tmp.replace(path)
    record=dict(symbol=symbol,month=str(sunday),feed=FEED,sha256=digest(path),ticks=len(ms),
                bars=table.num_rows,missing=missing,first=int(ms[0]),last=int(ms[-1]))
    save(meta,record)
    return record


def collect(window=LEGACY):
    base,first,last,test=window
    import MetaTrader5 as mt
    if not mt.initialize(timeout=10000):
        raise RuntimeError('MT5 unavailable')
    rows,errors=[],[]
    try:
        check_terminal(mt)
        for n in range((last-first).days//7,-1,-1):
            day=first+timedelta(weeks=n)
            for symbol in SYMBOLS:
                try:
                    rows.append(block(mt,symbol,day,base))
                except (OSError,ValueError,RuntimeError) as error:
                    check_terminal(mt)
                    errors.append(dict(symbol=symbol,date=str(day),error=str(error)))
                    print(errors[-1],flush=True)
            print(day,len(rows),len(errors),flush=True)
    finally:
        mt.shutdown()
    save(base/'index.json',dict(start=str(first),end=str(last),test=str(test),feed=FEED,
         clock='Europe/Helsinki',done=rows,errors=errors,total=len(rows)+len(errors),running=False))
    return int(bool(errors))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spring',action='store_true')
    raise SystemExit(collect(SPRING if parser.parse_args().spring else LEGACY))
