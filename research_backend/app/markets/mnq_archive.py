"""Ingest user-licensed Databento GLBX.MDP3 outright MNQ OHLCV-1m CSVs locally."""
import csv
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal

from scripts.ai_history import ROOT, digest

INBOX = ROOT / 'mnq-inbox'
STORE = ROOT / 'mnq.sqlite3'


def decode(row, now):
    match = re.fullmatch(r'MNQ([HMUZ])([0-9]{1,2})', row['symbol'])
    if not match or row['publisher_id'] != '1' or row['rtype'] != '33':
        raise ValueError('Expected GLBX.MDP3 outright MNQ minute bars')
    raw = row['ts_event']
    if raw.isdigit():
        ns = int(raw)
        if ns % 60_000_000_000:
            raise ValueError('Unaligned timestamp')
        instant = datetime.fromtimestamp(ns//1_000_000_000,UTC)
    else:
        if not re.fullmatch(r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:00(?:\.0+)?(?:Z|\+00:00)',raw):
            raise ValueError('Expected ISO UTC minute')
        instant = datetime.fromisoformat(raw)
    year = next((y for y in range(instant.year,instant.year+3)
                 if str(y).endswith(match[2])), None)
    month = ('HMUZ'.index(match[1])+1)*3
    instrument, volume = int(row['instrument_id']), int(row['volume'])
    if (not year or (year,month)<(instant.year,instant.month) or instant.year < 2019 or
            instant.timestamp()+60 > now.timestamp() or instrument <= 0 or volume <= 0):
        raise ValueError('Invalid contract, volume or unfinished minute')
    prices = [Decimal(row[field])*4 for field in ('open','high','low','close')]
    if not all(x.is_finite() and 0<x<4_000_000 and x==int(x) for x in prices):
        raise ValueError('Expected prices in index points on the 0.25 tick grid')
    o,h,l,c = map(int,prices)
    if not l<=min(o,c)<=max(o,c)<=h:
        raise ValueError('Invalid OHLC range')
    return (f'MNQ{match[1]}{year}', int(instant.timestamp()), instrument, o,h,l,c,volume)


def scan():
    INBOX.mkdir(exist_ok=True, parents=True)
    now = datetime.now(UTC)
    rejected = 0
    with closing(sqlite3.connect(STORE)) as con:
        con.executescript("""
          CREATE TABLE IF NOT EXISTS bars(contract TEXT,utc INTEGER,instrument INTEGER,
              open_ticks INTEGER,high_ticks INTEGER,low_ticks INTEGER,close_ticks INTEGER,
              volume INTEGER, PRIMARY KEY(contract,utc)) WITHOUT ROWID;
          CREATE TABLE IF NOT EXISTS sources(sha TEXT PRIMARY KEY, imported TEXT);
        """)
        for path in sorted(INBOX.glob('*.csv')):
            try:
                if path.is_symlink() or path.stat().st_size>1_000_000_000:
                    raise ValueError('Invalid inbox file')
                sha = digest(path)
                if con.execute('SELECT 1 FROM sources WHERE sha=?',(sha,)).fetchone():
                    continue
                with con, path.open(encoding='utf-8-sig',newline='') as stream:
                    count = 0
                    for row in csv.DictReader(stream,strict=True):
                        values = decode(row,now)
                        if not con.execute('INSERT OR IGNORE INTO bars VALUES(?,?,?,?,?,?,?,?)',values).rowcount:
                            existing = con.execute('SELECT * FROM bars WHERE contract=? AND utc=?',values[:2]).fetchone()
                            if existing != values:
                                raise ValueError('Conflicting minute')
                        count += 1
                    if not count or digest(path)!=sha:
                        raise ValueError('Empty or changed CSV')
                    con.execute('INSERT INTO sources VALUES(?,?)',(sha,now.isoformat()))
            except (OSError,ValueError,ArithmeticError,TypeError,KeyError,csv.Error):
                rejected += 1
    return rejected


def status():
    if not STORE.exists():
        return []
    with closing(sqlite3.connect(STORE)) as con:
        con.row_factory = sqlite3.Row
        return [dict(row) for row in con.execute("""SELECT contract,COUNT(*) bars,
            MIN(utc) first,MAX(utc) last FROM bars GROUP BY contract ORDER BY contract""")]
