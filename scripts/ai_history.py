"""Resumable Exness Standard UTC bid/ask capture for the local research store."""
import json
import time
from datetime import UTC, date, datetime, timedelta
from hashlib import file_digest
from urllib.request import urlopen
from zipfile import ZipFile
from uuid import uuid4

from research_backend.app.config import MARKET_DIR
from research_backend.app.markets.contracts import FX

ROOT = MARKET_DIR / 'ai-data'
RAW = ROOT / 'raw'
SYMBOLS = ('XAUUSD', 'XAGUSD', *FX)
LOCAL = ('EURUSD', 'GBPUSD', 'AUDUSD', 'NZDUSD')
DAY = timedelta(days=1)


def window():
    today = datetime.now(UTC).date()
    try:
        start = today.replace(year=today.year-5)
    except ValueError:
        start = date(today.year-5, 2, 28)
    return start, today-DAY


def months(start, end):
    cursor = end.replace(day=1)
    while cursor >= start.replace(day=1):
        a = max(cursor,start)
        b = min(end,(cursor+31*DAY).replace(day=1)-DAY)
        if a != b or a.weekday()!=5:
            yield cursor
        cursor = (cursor-DAY).replace(day=1)


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.'+uuid4().hex)
    tmp.write_text(json.dumps(data), encoding='utf8')
    for attempt in range(7):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            # Windows can briefly deny replacement while a progress reader has it open.
            if attempt==6:
                raise
            time.sleep(.05*(attempt+1))


def obtain(symbol, month, end, *, offline=False, validate=None, refresh=False):
    name = f'Exness_{symbol}_{month:%Y_%m}.zip'
    url = f'https://ticks.ex2archive.com/ticks/{symbol}/{month:%Y/%m}/{name}'
    RAW.mkdir(exist_ok=True, parents=True)
    path = RAW / name
    receipt = RAW / (name+'.json')
    if (offline or not refresh) and path.exists() and receipt.exists():
        info = json.loads(receipt.read_bytes())
        if info.get('url') == url and info.get('through','') >= str(end) and digest(path) == info.get('digest'):
            return path, info
    if offline:
        raise FileNotFoundError('Missing or stale monthly archive')
    tmp = path.with_suffix('.'+uuid4().hex)
    try:
        for attempt in range(3):
            try:
                with urlopen(url, timeout=60) as stream, tmp.open('wb') as out:
                    while block := stream.read(1024*1024):
                        if out.tell()+len(block) > 320_000_000:
                            raise ValueError('Oversized input')
                        out.write(block)
                with ZipFile(tmp) as archive:
                    if archive.namelist() != [path.with_suffix('.csv').name]:
                        raise ValueError('Unexpected file')
                break
            except OSError as exc:
                if attempt == 2 or getattr(exc,'code',None) in (403,404,429):
                    raise
                time.sleep(2**attempt)
        last=validate(tmp) if validate else None
        info = dict(url=url, digest=digest(tmp), through=str(end), ts=datetime.now(UTC).isoformat(),
                    last=last)
        tmp.replace(path)
        save(receipt, info)
        return path, info
    finally:
        tmp.unlink(missing_ok=True)
