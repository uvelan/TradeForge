"""Prepare a separate, non-overlapping Exness archive for a chronological replication."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import pyarrow.parquet as pq

from scripts.ai_history import ROOT, SYMBOLS, DAY, digest, months, obtain, save
from scripts.ai_index import candles
from scripts.midnight_exness import month_ticks, FEED

FIRST, LAST = date(2019,1,1), date(2021,10,31)
HISTORY = ROOT/'replications'/'201901-202110'


def capture(key,root=None):
    symbol,month = key
    path = (root or HISTORY)/'minutes'/symbol/f'{month:%Y-%m}.parquet'
    meta = path.with_suffix('.json')
    try:
        if path.exists() and meta.exists():
            saved = json.loads(meta.read_bytes())
            if saved['sha256']==digest(path):
                return saved
        end=(month+31*DAY).replace(day=1)-DAY
        raw,receipt=obtain(symbol,month,end)
        ms,bid,ask=month_ticks(raw,symbol,month,supported=SYMBOLS)
        table=candles(ms,bid,ask)
        path.parent.mkdir(exist_ok=True,parents=True)
        tmp=path.with_suffix('.writing')
        pq.write_table(table,tmp,compression='zstd')
        with tmp.open('rb') as source:
            if not table.equals(pq.read_table(source)):
                raise ValueError('Failed round trip')
        for attempt in range(5):
            try:
                tmp.replace(path)
                break
            except PermissionError:
                if attempt==4:
                    raise
                time.sleep(.2*(attempt+1))
        record=dict(symbol=symbol,month=f'{month:%Y-%m}',start=str(month),end=str(end),source=receipt,
                    sha256=digest(path),ticks=len(ms),bars=table.num_rows,first=int(ms[0]),last=int(ms[-1]))
        save(meta,record)
        return record
    except Exception as err:
        print(symbol,month,err,flush=True)
        return dict(symbol=symbol,month=f'{month:%Y-%m}',error=str(err)[:130])


def main(root=None,first=None,last=None):
    root,first,last=root or HISTORY,first or FIRST,last or LAST
    archive=json.loads((ROOT/'index.json').read_bytes())
    if str(last)>=archive['start']:
        raise ValueError('Replication overlaps the active archive')
    keys=[(s,m) for m in months(first,last) for s in SYMBOLS]
    with ThreadPoolExecutor(4) as pool:
        results=list(pool.map(lambda key:capture(key,root),keys))
    index=dict(start=str(first),end=str(last),feed=FEED,running=False,total=len(keys),
               errors=[r for r in results if 'error' in r],done=[r for r in results if 'error' not in r])
    save(root/'index.json',index)
    print(len(index['done']),len(index['errors']))
    return int(bool(index['errors']))


if __name__=='__main__':
    raise SystemExit(main())
