"""Capture independent MT5 evidence for selected empty weekdays in the Exness index."""
import argparse
import json
from datetime import UTC, date, datetime

import pyarrow.parquet as pq

from scripts.ai_history import ROOT, SYMBOLS, digest, save
from scripts.ai_index import candles, read_ticks
from scripts.midnight_archive import FEED, extract

FOLDER = ROOT / 'alternate' / 'mt5'


def capture(mt, symbol, day):
    report = json.loads((ROOT/'index.json').read_bytes())
    if not any(row['symbol']==symbol and str(day) in row['missing'] for row in report['done']):
        raise ValueError('Select a recorded empty weekday')
    FOLDER.mkdir(exist_ok=True, parents=True)
    path = FOLDER/f'{symbol}-{day}.parquet'
    extract(mt, symbol, day, path)
    part = dict(symbol=symbol, day=str(day), file=path.name, feed=FEED, clock='UTC',
                rows=pq.ParquetFile(path).metadata.num_rows, sha256=digest(path),
                captured=datetime.now(UTC).isoformat())
    ticks = read_ticks(FOLDER, day, part)
    if not len(ticks):
        raise ValueError('No secondary quotes for this date')
    bars = candles(*ticks.T, feed=FEED)
    out = path.with_suffix('.minutes.parquet')
    pq.write_table(bars, out, compression='zstd')
    part.update(bars=bars.num_rows, minutes_sha256=digest(out))
    save(path.with_suffix('.json'),part)
    return part


if __name__ == '__main__':
    import MetaTrader5 as mt
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('symbol', choices=SYMBOLS)
    parser.add_argument('days', nargs='+', type=date.fromisoformat)
    args = parser.parse_args()
    if not mt.initialize(timeout=10000):
        raise RuntimeError('MT5 history unavailable')
    try:
        for d in args.days:
            print(capture(mt,args.symbol,d))
    finally:
        mt.shutdown()
