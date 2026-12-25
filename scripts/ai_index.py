"""Build a rolling five-year Exness Standard UTC minute index from audited tick sources."""
import argparse
import json
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from functools import lru_cache
from threading import Lock
from time import monotonic

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from research_backend.app.config import STORAGE_ROOT
from scripts.ai_history import (DAY, LOCAL, RAW, ROOT, SYMBOLS, digest, months,
                                obtain, save, window)
from scripts.midnight_exness import millis, month_ticks
from research_backend.app.three_candle_backtest import archive, read_ticks, EXNESS


@lru_cache(maxsize=4)
def local_days(symbol):
    mapping = {}
    for folder in ('midnight-history/exness', 'crt-five-year/ex-extra'):
        root = STORAGE_ROOT / folder
        if (root / 'manifest.json').exists():
            parts, _ = archive(root, symbol, EXNESS, optional=True)
            mapping.update({day:(root, part) for day,part in parts.items()})
    return mapping


def dates(a, b):
    return [a + i*DAY for i in range((b-a).days+1)]


def quotes(symbol, first, a, b, offline, *, refresh=False):
    path = RAW / f'Exness_{symbol}_{first:%Y_%m}.zip'
    if not refresh and symbol in LOCAL and not path.exists():
        parts = local_days(symbol)
        keys = [d for d in dates(a,b) if d.weekday()!=5]
        if keys and all(d in parts for d in keys) and b < datetime.now(UTC).date().replace(day=1):
            rows = [read_ticks(parts[d][0], d, parts[d][1]) for d in keys]
            receipts = [parts[d][1]['sha256'] if parts[d][1] else None for d in keys]
            return np.concatenate(rows).T, dict(daily_sha256=receipts)
    stream = None

    def validate(tmp):
        nonlocal stream
        stream = month_ticks(tmp, symbol, first, supported=SYMBOLS)
        current = ROOT / 'minutes' / symbol / f'{first:%Y-%m}.json'
        if current.exists() and stream[0][-1] < json.loads(current.read_bytes())['last']:
            raise ValueError('Source would truncate the previous month snapshot')
        return int(stream[0][-1])

    path, receipt = obtain(symbol, first, b, offline=offline, validate=validate,refresh=refresh)
    if stream is None:
        validate(path)
    return stream, receipt


def candles(ms, bid, ask, *, feed=EXNESS):
    """Never fabricate a quote for a missing minute. Preserve equal-time source order."""
    minute = ms // 60000
    start = np.r_[0, np.flatnonzero(minute[1:] != minute[:-1])+1]
    stop = np.r_[start[1:], len(ms)]
    data = dict(time=pa.array(minute[start]*1000*60, type=pa.timestamp('ms', tz='UTC')),
                ticks=stop-start)
    for key, side in (('bid', bid), ('ask', ask)):
        data[key+'_open'] = side[start]
        data[key+'_high'] = np.maximum.reduceat(side, start)
        data[key+'_low'] = np.minimum.reduceat(side, start)
        data[key+'_close'] = side[stop-1]
    return pa.table(data).replace_schema_metadata({'price_scale':'100000', 'feed':feed})


def partition(symbol, month, a, b, offline):
    path = ROOT / 'minutes' / symbol / f'{month:%Y-%m}.parquet'
    meta = path.with_suffix('.json')
    refresh=False
    last_weekday=b-max(0,b.weekday()-4)*DAY
    if meta.exists() and path.exists():
        old = json.loads(meta.read_bytes())
        # A requested end date does not prove the final weekday was published.
        refresh=(not offline and a<=last_weekday and old['last']<millis(last_weekday)
                 and old.get('retry_after','')<=str(datetime.now(UTC).date()))
        if not refresh and old['start']==str(a) and old['end']==str(b) and old['sha256']==digest(path):
            return old
    (ms, bid, ask), source = quotes(symbol, month, a, b, offline,refresh=refresh)
    left, right = ms.searchsorted([millis(a), millis(b+DAY)])
    if left==right:
        raise ValueError('No quotes in requested dates')
    ms = ms[left:right]
    table = candles(ms, bid[left:right], ask[left:right])
    missing = [str(d) for d in dates(a,b) if d.weekday()<5 and
               ms.searchsorted(millis(d))==ms.searchsorted(millis(d+DAY))]
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix('.writing')
    pq.write_table(table, tmp, compression='zstd')
    if not pq.read_table(tmp).equals(table):
        raise ValueError('Parquet verification failed')
    record = dict(symbol=symbol, month=f'{month:%Y-%m}', start=str(a), end=str(b), source=source,
                  sha256=digest(tmp), ticks=len(ms), bars=table.num_rows, missing=missing,
                  first=int(ms[0]), last=int(ms[-1]))
    if refresh and record['last']<millis(last_weekday):
        today=datetime.now(UTC).date()
        record['retry_after']=str(today+(1 if b>=today-7*DAY else 30)*DAY)
    tmp.replace(path)
    save(meta, record)
    return record


def build(offline=False, stop=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    # Share an OS-backed lease between CLI invocations and the API. A crash releases it.
    with closing(sqlite3.connect(ROOT/'lease.sqlite3', timeout=0)) as lease:
        lease.execute('BEGIN IMMEDIATE')
        local_days.cache_clear()
        return _build(offline, stop)


def _build(offline, stop):
    start, end = window()
    todo = []
    for month in months(start, end):
        a, b = max(start, month), min(end, (month+31*DAY).replace(day=1)-DAY)
        todo.extend((symbol, month, a, b) for symbol in SYMBOLS)
    report = dict(start=str(start),end=str(end),feed=EXNESS, total=len(todo),done=[],errors=[],running=True)
    lock = Lock()
    published = 0

    def publish():
        nonlocal published
        published = monotonic()
        report['updated'] = datetime.now(UTC).isoformat()
        save(ROOT/'index.json', report)

    def process(item):
        symbol, m, a, b = item
        if stop and stop.is_set():
            return
        try:
            record = partition(symbol, m, a, b, offline)
            result = {k:v for k,v in record.items() if k!='source'}
            key = 'done'
        except Exception as exc:
            result = dict(symbol=symbol,month=f'{m:%Y-%m}',reason=type(exc).__name__)
            key = 'errors'
            print('Missing',result,flush=True)
        with lock:
            report[key].append(result)
            if monotonic()-published >= 1:
                publish()

    publish()
    complete = False
    try:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(process,todo))
        complete = len(report['done'])+len(report['errors']) == len(todo)
    finally:
        report['running'] = False
        report['interrupted'] = not complete
        publish()
    print('Indexed',len(report['done']),'errors',len(report['errors']),flush=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline',action='store_true')
    raise SystemExit(int(bool(build(parser.parse_args().offline)['errors'])))
