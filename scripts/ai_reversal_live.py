"""Independent read-only MT5 shadow worker for the London reversal.

There is deliberately no broker-order or momentum-book writer here. A diagnostic
outcome is measured from the first eligible tick after actual observation.
"""
import argparse
from contextlib import closing
from datetime import UTC, datetime, timedelta
from functools import lru_cache
import sqlite3
import time

from scripts import ai_live_paper as live, ai_reversal as rev, ai_reversal_history as hist
from scripts.ai_paper import exposure_limit
from scripts.ai_history import ROOT, save
from scripts.ai_replication import read
from scripts.ai_reversal_forecast import History, WINDOW


def warm_history(history,day,mt=None):
    """Load only completed demo days. Recent days use the checked terminal."""
    from scripts.ai_reversal_study import DemoArchive
    if history is None or getattr(history,'ready_for',None)==day:
        return
    archive=DemoArchive()
    d=day-WINDOW
    recent=False
    while d<day:
        if d.weekday()<5 and d not in history.days:
            symbols=(rev.SYMBOL,rev.PEER)
            if all((s,d) in archive.parts or (ROOT/'reversals'/'demo-cache'/f'{s}-{d}.json').exists()
                   for s in symbols):
                history.add(d,[archive.quotes(s,d) for s in symbols])
            elif mt is not None:
                left=rev.hours(d)[0]*rev.MINUTE
                history.add(d,[live.ticks(mt,s,left-rev.MINUTE,left+4*rev.HOUR+rev.MINUTE) for s in symbols])
            else:
                recent=True
        d+=timedelta(days=1)
    if not recent:
        history.ready_for=day

def observe(zones,hour,primary,peer,now,started,*,candidate=False,structure=False,momentum=False,history=None,discovery=False):
    def until(data):
        right=data[0].searchsorted(now,side='right')
        return tuple(v[:right] for v in data)
    a,b=until(primary),until(peer)
    row=rev.inspect(zones,hour,a,b,wick=discovery)
    if structure or momentum or history is not None:
        row=rev.structure_decision(row,b)
        if momentum or history is not None:
            row=rev.momentum_decision(row,a)
        if history is not None:
            row=history.decide(row,a,b)
    elif candidate:
        row=rev.entry_decision(row)
    if row['state']=='SIGNAL':
        at=row['signal_ms']
        if at<started or now-at>rev.FRESH or now//rev.MINUTE!=at//rev.MINUTE:
            row.update(state='MISSED')
        else:
            row.update(observed_ms=now)
    return row


def schedule(now):
    day=datetime.fromtimestamp(now/1000,UTC).date()
    for delta in range(5):
        date=day+timedelta(days=delta)
        if date.weekday()>=5:
            continue
        for hour in rev.hours(date):
            if now<(hour+60)*rev.MINUTE:
                return hour
    raise ValueError('Missing London session')


@lru_cache(maxsize=1)
def context(mt,hour,structure=False,discovery=False):
    start=hour-60*rev.LOOKBACK
    history=[]
    for s in (rev.SYMBOL,rev.PEER):
        stream=live.ticks(mt,s,start*rev.MINUTE,hour*rev.MINUTE)
        rates=hist.native(mt,s,start,hour)
        halves=hist.native(mt,s,start,hour,half=True)
        history.append(hist.repair(stream,range(start,hour,60),rates,halves)[0])
    return (rev.contexts(*history,hour,structure=structure,paired=discovery,wick=discovery),
            rev.context_reason(*history,hour))


def advance(mt,book,now,started,history=None):
    if book.get('version')==rev.PERSISTENCE and history is None:
        raise ValueError('Historical forecast unavailable')
    hour=schedule(now)
    rows=book['observations']
    active=hour*rev.MINUTE<=now
    book.update(status='MONITORING' if active else 'OUTSIDE_LONDON',session_ms=hour*rev.MINUTE)
    # An outcome may extend beyond the signal hour. Rebuild it deterministically
    # from the actual observation time, including after a restart.
    for row in rows:
        if row['state'] not in ('SIGNAL','PENDING','OPEN'):
            continue
        stream=live.ticks(mt,rev.SYMBOL,row['signal_ms'],now)
        result=rev.simulate(row,stream,history=history)
        # A truncated or revised history cannot undo or reprice a recorded fill.
        if row['state']=='OPEN' and (result['state'] in ('PENDING','EXPIRED') or
                any(result[key]!=row[key] for key in ('filled_ms','entry','risk','target'))):
            row.update(state='UNPRICED',closed_ms=now)
            continue
        if result['state']=='PENDING' and now-row['signal_ms']>rev.FRESH:
            result.update(state='EXPIRED',filter='STALE')
        if result['state']=='OPEN' and (not len(stream[0]) or now-stream[0][-1]>rev.MINUTE):
            result.update(state='UNPRICED',closed_ms=now)
        row.update(result)
    if not active:
        return
    if rows and rows[-1]['hour']==hour and 'signal_ms' in rows[-1]:
        return
    momentum=book.get('version') in (rev.MOMENTUM,rev.PERSISTENCE)
    structure=book.get('version')==rev.STRUCTURE or momentum
    discovery=book.get('version')==rev.DISCOVERY
    zones,reason=context(mt,hour,structure,discovery)
    if not zones:
        row=dict(hour=hour,state=reason)
    else:
        streams=[live.ticks(mt,s,hour*rev.MINUTE,now) for s in (rev.SYMBOL,rev.PEER)]
        row=observe(zones,hour,*streams,live.clock(),started,
                    candidate=book.get('version')==rev.CANDIDATE,structure=structure,momentum=momentum,
                    history=history,discovery=discovery)
        if (history is not None or discovery) and row['state']=='SIGNAL':
            finished=live.clock()
            if finished-row['signal_ms']>rev.FRESH or finished//rev.MINUTE!=row['signal_ms']//rev.MINUTE:
                row.update(state='MISSED')
                row.pop('observed_ms',None)
            else:
                row['observed_ms']=finished
        if row['state']=='SIGNAL':
            ledger=[dict(r,model='Forex',decided_ms=r['observed_ms'],
                         state='PENDING' if r['state']=='SIGNAL' else r['state'])
                    for r in rows if 'observed_ms' in r]
            veto=exposure_limit('Forex',ledger,row['observed_ms'])
            if veto:
                row.update(state=veto)
    if rows and rows[-1]['hour']==hour:
        rows[-1]=row
    else:
        rows.append(row)


def watch(version=rev.VERSION):
    import MetaTrader5 as mt
    base=ROOT/'reversals'/version
    base.mkdir(parents=True,exist_ok=True)
    file=base/'shadow.json'
    stop=base/'stop-shadow'
    with closing(sqlite3.connect(base/'shadow.sqlite3',timeout=0)) as owner:
        owner.execute('BEGIN IMMEDIATE')
        stop.unlink(missing_ok=True)
        started=live.clock()
        book=read(file) if file.exists() else dict(feed=live.FEED,version=version,
            observations=[],order_authority=False,diagnostic_only=True)
        if (book['feed']!=live.FEED or book['version']!=version or
                book['order_authority'] is not False or book['diagnostic_only'] is not True):
            raise ValueError('Unexpected shadow source')
        connected=False
        history=History() if version==rev.PERSISTENCE else None
        warmed=None
        try:
            while not stop.exists():
                now=live.clock()
                pending=any(r['state'] in ('SIGNAL','PENDING','OPEN') for r in book['observations'])
                active=schedule(now)*rev.MINUTE<=now
                try:
                    day=datetime.fromtimestamp(now/1000,UTC).date()
                    if history is not None and warmed!=day:
                        warm_history(history,day)
                        warmed=day
                    if active or pending:
                        if not connected and not mt.initialize(timeout=8000):
                            raise RuntimeError('Terminal unavailable')
                        live.check_terminal(mt)
                        if not connected:
                            for symbol in (rev.SYMBOL,rev.PEER):
                                if not mt.symbol_select(symbol,True):
                                    raise RuntimeError('Pair unavailable')
                            connected=True
                        if history is not None:
                            warm_history(history,day,mt)
                    if history is not None:
                        book['history_sessions']=len(history.days)
                    advance(mt,book,now,started,history)
                except (RuntimeError,ValueError,OSError):
                    book['status']='FEED_UNAVAILABLE'
                    mt.shutdown()
                    connected=False
                    context.cache_clear()
                book.update(updated_ms=live.clock())
                save(file,book)
                delay=min(10,max(.25,(schedule(now)*rev.MINUTE-now)/1000))
                time.sleep(.5 if active or pending else delay)
        finally:
            book.update(status='STOPPED',updated_ms=live.clock())
            save(file,book)
            mt.shutdown()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stop',action='store_true')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--candidate',action='store_true')
    mode.add_argument('--structure',action='store_true')
    mode.add_argument('--momentum',action='store_true')
    mode.add_argument('--persistence',action='store_true')
    mode.add_argument('--discovery',action='store_true')
    args=parser.parse_args()
    version=(rev.DISCOVERY if args.discovery else rev.PERSISTENCE if args.persistence else rev.MOMENTUM if args.momentum else rev.STRUCTURE if args.structure
             else rev.CANDIDATE if args.candidate else rev.VERSION)
    if args.stop:
        base=ROOT/'reversals'/version
        base.mkdir(parents=True,exist_ok=True)
        (base/'stop-shadow').touch()
    else:
        watch(version)
