"""One UTC session of diagnostic model paper trading with read-only MT5 ticks."""
import argparse
from contextlib import closing
from datetime import UTC, datetime, timedelta
import sqlite3
import time

import numpy as np

from scripts import ai_features as ft, ai_top_down as charts
from scripts.ai_forward import forecast, restore, warmup
from scripts.ai_history import ROOT, SYMBOLS, save
from scripts.ai_index import candles
from scripts.ai_paper import ACTIVE, DAY, FRESH, MINUTE, advance, decide
from scripts.ai_paper_report import publish_report
from scripts.ai_replication import read
from scripts.midnight_archive import FEED, check_terminal, wall_label

BOOK = ROOT/'paper-diagnostics'


def clock():
    return time.time_ns()//1_000_000


def ticks(mt, symbol, start, stop):
    """Half-open UTC interval, preserving broker order at timestamp ties."""
    a, b = (datetime.fromtimestamp(ms/1000, UTC) for ms in (start, stop))
    left, right = wall_label(a), wall_label(b)
    if right-b != left-a:
        raise ValueError('Broker clock transition')
    check_terminal(mt)
    q = mt.copy_ticks_range(symbol, left, right, mt.COPY_TICKS_ALL)
    check_terminal(mt)
    if q is None:
        raise RuntimeError('Tick history unavailable')
    ms = q['time_msc']-int((left-a).total_seconds()*1000)
    keep = (ms >= start) & (ms < stop)
    ms = ms[keep]
    bid, ask = (np.rint(q[k][keep]*100000).astype('int64') for k in ('bid', 'ask'))
    if np.any(np.diff(ms)<0) or np.any(bid<=0) or np.any(ask<bid):
        raise ValueError('Invalid tick order or prices')
    return ms, bid, ask


def snapshot(mt, prefix, at):
    history, quotes = {}, {}
    for symbol in SYMBOLS:
        old, data = prefix[symbol]
        start = max((int(old[-1])+1)*MINUTE, at//DAY*DAY)
        ms, bid, ask = ticks(mt, symbol, start, at)
        if not len(ms) or ms[-1]//MINUTE != at//MINUTE or at-ms[-1] > FRESH:
            return None
        quotes[symbol] = dict(at=int(ms[-1]), bid=int(bid[-1]), ask=int(ask[-1]))
        table = candles(ms, bid, ask, feed=FEED)
        times = table['time'].to_numpy().astype('datetime64[m]').astype('int64')
        history[symbol] = (np.r_[old, times],
                           {k: np.r_[data[k], table[k].to_numpy()] for k in ft.FIELDS})
    return history, quotes


def prior_days(mt, history, day):
    """Bridge the weekly archive to yesterday with completed demo quotes only."""
    from scripts.ai_cross_feed import block
    end = int(datetime.combine(day, datetime.min.time(), UTC).timestamp()*1000)
    sunday = day-timedelta(days=(day.weekday()+1)%7)
    # Cache only completed weeks on the same demo feed, separate from the
    # frozen replication archive. Keep the 90+42 day correction history.
    cache = BOOK/'prior'
    for symbol, (old, data) in history.items():
        first = sunday-timedelta(weeks=29)
        while first < sunday:
            if int(datetime.combine(first,datetime.min.time(),UTC).timestamp()/60) > old[-1]:
                part = block(mt, symbol, first, cache)
                index = dict(feed=FEED, start=str(first), end=str(first+timedelta(days=5)), done=[part])
                times, values = ft.history(cache, index, symbol)
                old = np.r_[old,times]
                data = {k:np.r_[data[k],values[k]] for k in ft.FIELDS}
            first += timedelta(weeks=1)
        keep = old >= end//MINUTE-203*1440
        old = old[keep]
        data = {k:v[keep] for k,v in data.items()}
        start = (int(old[-1])//1440+1)*DAY
        if end-start > 14*DAY:
            raise ValueError('Refresh the prior demo archive before forward scoring')
        for left in range(start, end, DAY):
            weekday = datetime.fromtimestamp(left/1000, UTC).weekday()
            if weekday == 5:
                continue
            # Sunday starts after the broker daylight saving transition.
            batch = ticks(mt, symbol, left+(6*3600000 if weekday == 6 else 0), left+DAY)
            if not len(batch[0]):
                continue
            table = candles(*batch, feed=FEED)
            times = table['time'].to_numpy().astype('datetime64[m]').astype('int64')
            old = np.r_[old, times]
            data = {k: np.r_[data[k], table[k].to_numpy()] for k in ft.FIELDS}
        history[symbol] = old, data


def monitor(mt, ledger, now):
    for p in ledger:
        if p['state'] not in ACTIVE:
            continue
        left = p.get('cursor', p['decided_ms']+1)
        if left >= now:
            continue
        if now-left > MINUTE:
            # Never jump an outage or replay a late fill.
            advance(p, [], now)
            continue
        batch = ticks(mt, p['symbol'], left, now)
        advance(p, zip(*(v.tolist() for v in batch)), now)
        p['cursor'] = now


def scan(mt, models, prefix, ledger, at):
    batch = snapshot(mt, prefix, at)
    if not batch:
        return None
    history, quotes = batch
    minute = at//MINUTE
    setups = charts.evaluate(history,quotes,minute)
    forecasts = {name: forecast(name, model, history, minute, setups) for name, model in models.items()}
    check_terminal(mt)
    now = clock()
    if now//MINUTE != minute or now-min(q['at'] for q in quotes.values()) > FRESH:
        return None
    rows = {}
    for name, result in forecasts.items():
        policy = models[name]['meta']['holdout']
        if result is None:
            rows[name] = dict(state='NO_SETUP', cutoff=policy['cutoff'], eligible=policy['eligible'])
            continue
        choice, floor = result
        quote = quotes[choice['symbol']]
        row = decide(name, choice, policy, floor, ledger, now, quote['at'],
                     bid=quote['bid'], ask=quote['ask'])
        rows[name] = row
        if row['state'] == 'PENDING':
            ledger.append(row.copy())
    return dict(minute=minute, decided_ms=now, quotes=quotes, models=rows,
                policy=charts.POLICY, setups=setups)


def session(mt, folder, start):
    day = datetime.fromtimestamp(start/1000, UTC).date()
    run, models = restore()
    path = folder/'book.json'
    book = read(path) if path.exists() else dict(run=run, trades=[], scans=[], feed=FEED,
                                                diagnostic_only=True, order_authority=False)
    if (book.get('run') != run or book.get('feed') != FEED
            or book.get('diagnostic_only') is not True or book.get('order_authority') is not False):
        raise ValueError('Paper book requires the same run, feed and diagnostic permissions')
    stop = folder/'stop'
    if stop.exists():
        stop.unlink()
    ledger = book['trades']
    end = start//DAY*DAY + (20*60+45)*MINUTE
    if start >= end or day.weekday() >= 5:
        raise ValueError('Outside diagnostic session hours')
    def publish(state):
        book.update(status=state, updated_ms=clock(), end_ms=end)
        save(path, book)
        try:
            publish_report(folder, book)
        except OSError as exc:
            print('Report unavailable', type(exc).__name__, flush=True)
    publish('WARMING_UP')
    try:
        check_terminal(mt)
        for symbol in SYMBOLS:
            if not mt.symbol_select(symbol, True):
                raise RuntimeError('Unavailable symbol '+symbol)
        prefix = warmup(models, day, lambda history: prior_days(mt, history, day))
        last = book['scans'][-1]['minute'] if book['scans'] else -1
        last_write = 0
        while True:
            now = clock()
            if stop.exists() or now > end+MINUTE:
                break
            active = any(p['state'] in ACTIVE for p in ledger)
            state = 'MONITORING'
            try:
                check_terminal(mt)
                if active:
                    monitor(mt, ledger, now)
                if now//MINUTE > last and 3000 <= now%MINUTE < 55000 and now < end:
                    row = scan(mt, models, prefix, ledger, now)
                    if row:
                        last = row['minute']
                        book['scans'].append(row)
                        print(last, {k:v['state'] for k,v in row['models'].items()}, flush=True)
                        last_write = 0
                        active = active or any(p['state'] in ACTIVE for p in ledger)
                    else:
                        state = 'WAITING_FOR_FRESH_QUOTES'
                elif now//MINUTE > last:
                    state = 'WAITING_FOR_FRESH_QUOTES'
            except RuntimeError as exc:
                state = 'FEED_UNAVAILABLE'
                print(type(exc).__name__, flush=True)
            if active or now-last_write >= 10000:
                publish(state)
                last_write = now
            time.sleep(1 if active or last == now//MINUTE else 2)
    except BaseException:
        publish('INTERRUPTED')
        raise
    for p in ledger:
        if p['state'] in ACTIVE:
            p.update(state='UNPRICED' if p['state']=='OPEN' else 'EXPIRED', closed_ms=clock())
    publish('STOPPED')


def week(start):
    monday = datetime.fromtimestamp(start/1000, UTC).date()
    monday -= timedelta(days=monday.weekday())
    return BOOK/str(monday)


def next_session(folder, start):
    if (folder/'stop').exists():
        return 'STOP'
    if datetime.fromtimestamp(start/1000, UTC).weekday() >= 5 or start//MINUTE%1440 >= 1245:
        return 'WAIT'
    path = folder/'book.json'
    if path.exists():
        book = read(path)
        if book['end_ms']//DAY == start//DAY and book.get('status') not in ('INTERRUPTED','STOPPED'):
            return 'WAIT'
    return 'START'


def run(folder, start):
    import MetaTrader5 as mt
    folder.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(BOOK/'owner.sqlite3', timeout=0)) as owner:
        owner.execute('BEGIN IMMEDIATE')
        if not mt.initialize(timeout=8000):
            raise RuntimeError('MT5 unavailable')
        try:
            session(mt, folder, start)
        finally:
            mt.shutdown()


def follow():
    """Leave the current paper book alone. Start the next weekday while research runs."""
    with closing(sqlite3.connect(BOOK/'follow.sqlite3', timeout=0)) as lock:
        lock.execute('BEGIN IMMEDIATE')
        while not (BOOK/'stop-follow').exists():
            start = clock()
            folder = week(start)
            action = next_session(folder,start)
            status = ROOT/'challengers'/'watch.json'
            if action == 'STOP' or (status.exists() and read(status)['state']=='PASSED'):
                return
            save(BOOK/'follow.json',dict(action=action, updated_ms=start))
            if action == 'START':
                try:
                    run(folder,start)
                except (RuntimeError, sqlite3.OperationalError) as exc:
                    save(BOOK/'follow.json',dict(action='RETRY', error=type(exc).__name__, updated_ms=clock()))
                    time.sleep(90)
            time.sleep(30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--stop', action='store_true', help='Stop local diagnostic sessions')
    actions.add_argument('--follow', action='store_true', help='Continue on weekdays during retraining')
    args = parser.parse_args()
    start = clock()
    folder = week(start)
    folder.mkdir(exist_ok=True, parents=True)
    if args.stop:
        (BOOK/'stop-follow').touch()
        (folder/'stop').touch()
    elif args.follow:
        (BOOK/'stop-follow').unlink(missing_ok=True)
        (folder/'stop').unlink(missing_ok=True)
        follow()
    else:
        run(folder,start)


if __name__ == '__main__':
    main()
