"""Offline tick replay with frozen London rules and the shared walk-forward gates."""
from collections import Counter
from datetime import date, timedelta
from functools import lru_cache
from uuid import uuid4

import numpy as np
import pandas as pd

from research_backend.app.three_candle_backtest import DEMO, STORAGE_ROOT, archive as manifest

from scripts import ai_features as ft, ai_index as source, ai_reversal as rev
from scripts import ai_reversal_history as hist
from scripts.ai_reversal_forecast import History
from scripts import ai_search as search, ai_walk_forward as wf
from scripts.ai_history import ROOT, digest, save
from scripts.ai_replication import read


class Archive:
    """Use the exact daily or monthly source recorded in each minute partition."""

    def __init__(self,index):
        self.parts={}
        self.sources={}
        warmup=date.fromisoformat(index['start'])-timedelta(days=1)
        for s in (rev.SYMBOL,rev.PEER):
            if warmup.weekday() in (4,5):  # first trading day already has Sunday
                continue
            root,record=source.local_days(s)[warmup]
            self.parts[s,warmup]=(root,record)
            if record:
                self.sources[record['file']]=record['sha256']
        for p in index['done']:
            s=p['symbol']
            if s not in (rev.SYMBOL,rev.PEER):
                continue
            part=read(ROOT/'minutes'/s/(p['month']+'.json'))
            if part['sha256']!=p['sha256'] or part['symbol']!=s:
                raise ValueError('Minute partition changed')
            start,end=map(date.fromisoformat,(p['start'],p['end']))
            receipts=part['source']
            days=[d for d in source.dates(start,end) if d.weekday()!=5]
            if 'daily_sha256' in receipts:
                for day,sha in zip(days,receipts['daily_sha256'],strict=True):
                    root,record=source.local_days(s)[day]
                    if (record and record['sha256'])!=sha:
                        raise ValueError('Daily receipt mismatch')
                    self.parts[s,day]=(root,record)
            else:
                for day in days:
                    self.parts[s,day]=(None,(start,end,receipts['digest']))

    @staticmethod
    @lru_cache(maxsize=2)
    def monthly(symbol,start,end,sha):
        stream,receipt=source.quotes(symbol,start.replace(day=1),start,end,True)
        if receipt.get('digest')!=sha:
            raise ValueError('Monthly receipt mismatch')
        return stream

    @lru_cache(maxsize=6)
    def quotes(self,symbol,day):
        root,item=self.parts[symbol,day]
        if root is not None:
            return tuple(source.read_ticks(root,day,item).T)
        stream=self.monthly(symbol,*item)
        left=source.millis(day)
        i,j=stream[0].searchsorted([left,left+86400000])
        return tuple(x[i:j] for x in stream)


class DemoArchive:
    """Independent MT5 receipts. Never substitute data from the other broker."""
    def __init__(self):
        self.parts={}
        self.sources={}
        for symbol,folder in ((rev.SYMBOL,'crt-extra-history'),(rev.PEER,'midnight-history/brokers-mt5')):
            for name in (folder,'crt-five-year/mt-extra'):
                path=STORAGE_ROOT/name
                items,sha=manifest(path,symbol,DEMO)
                self.sources[name]=sha
                for day,item in items.items():
                    self.parts[symbol,day]=(path,item)

    @lru_cache(maxsize=6)
    def quotes(self,symbol,day):
        part=self.parts.get((symbol,day))
        if part is not None:
            return tuple(source.read_ticks(part[0],day,part[1]).T)
        # Extend only after the frozen daily archive, from the same demo feed.
        if day<=max(d for s,d in self.parts if s==symbol):
            raise ValueError('Missing MT5 archive day '+str(day))
        from scripts import ai_live_paper as live
        path=ROOT/'reversals'/'demo-cache'/f'{symbol}-{day}.npz'
        receipt=path.with_suffix('.json')
        if not receipt.exists():
            import MetaTrader5 as mt
            if not mt.initialize(timeout=8000):
                raise RuntimeError('MT5 unavailable')
            try:
                left=source.millis(day)
                ms,bid,ask=live.ticks(mt,symbol,left,left+live.DAY)
            finally:
                mt.shutdown()
            if not len(ms):
                raise ValueError('No MT5 ticks')
            path.parent.mkdir(exist_ok=True,parents=True)
            np.savez_compressed(path,ms=ms,bid=bid,ask=ask)
            save(receipt,dict(feed=live.FEED,sha256=digest(path)))
        info=read(receipt)
        if live.FEED!=DEMO or info['feed']!=DEMO or info['sha256']!=digest(path):
            raise ValueError('Demo source changed')
        self.sources[path.name]=info['sha256']
        with np.load(path,allow_pickle=False) as data:
            return tuple(data[k] for k in ('ms','bid','ask'))


def exposure(rows):
    if rows.empty:
        return rows.copy()
    # The constant sorting key simply orders mechanical signals by time.
    # No synthetic model prediction or score is used for approval.
    return wf.book([rows.assign(score=0.)],False).drop(columns='score')


def evaluate(rows,dates):
    """Separate raw diagnostics from qualified months and carry exposure across folds."""
    raw=exposure(rows)
    test=raw.loc[raw.minute>=dates[0]*1440]
    folds=[]
    eligible=[]
    for j,(a,b) in enumerate(zip(dates,dates[1:])):
        quarter=dates[3*(j//3)]
        train=int((rows.closed_ms<(quarter-455)*86400000).sum())
        calibration=int(((rows.minute>=(quarter-455)*1440)&
                         (rows.closed_ms<(quarter-365)*86400000)).sum())
        selection=raw.loc[(raw.minute>=(a-365)*1440)&(raw.closed_ms<a*86400000)]
        metrics=search.measure(selection,a-365)
        passed=min(train,calibration)>=100 and metrics['passed']
        folds.append(dict(start=wf.stamp(a),end=wf.stamp(b-1),train=train,calibration=calibration,
                          selection=metrics,eligible=passed))
        if passed:
            eligible.append(rows.loc[(rows.minute>=a*1440)&(rows.minute<b*1440)])
    qualified=exposure(pd.concat(eligible,ignore_index=True) if eligible else rows.iloc[:0])
    validation=wf.assess(qualified,dates)
    return dict(folds=folds,qualified_months=sum(f['eligible'] for f in folds),
                five_year=wf.stats(raw),diagnostic=wf.assess(test,dates),validated=validation,
                passed=validation['passed']),raw,qualified


def replay(index,demo=False,*,candidate=False,structure=False,momentum=False,persistence=False,discovery=False):
    if demo:
        archive=DemoArchive()
    else:
        ft.check_index(index)
        archive=Archive(index)
        for s in (rev.SYMBOL,rev.PEER):
            ft.history(ROOT,index,s)  # Verify the frozen partition inventory.
    start,end=map(date.fromisoformat,(index['start'],index['end']))
    symbols=rev.SYMBOL,rev.PEER
    rates={s:[hist.demo_cache(s,source.millis(start)//rev.MINUTE-720,
                             source.millis(end)//rev.MINUTE+1440,archive.sources,half=half)
              for half in (False,True)] if demo else [] for s in symbols}
    coverage={s:Counter() for s in symbols}
    restored={s:{} for s in symbols}
    history=History() if persistence else None
    modes=(('revised','paired','wick','discovery') if discovery else
           ('momentum','persistence') if persistence else ('structure','momentum') if momentum else ('candidate','structure') if structure
           else ('revised','candidate') if candidate else ('history_only','revised'))
    results={key:[] for key in modes}
    for day in source.dates(start,end):
        if day.weekday()>=5:
            continue
        london=rev.hours(day)
        needed=range(london[0]-rev.LOOKBACK*60,london[-1],60)
        charts=[]
        quotes=[]
        for s in symbols:
            current=archive.quotes(s,day)
            previous=archive.quotes(s,day-timedelta(days=1))
            both=tuple(np.concatenate(parts) for parts in zip(previous,current))
            chart,issues=hist.repair(both,needed,*rates[s])
            charts.append(chart)
            coverage[s]['complete']+=len(needed)-len(issues)
            coverage[s].update(issues.values())
            restored[s].update({str(h):dict(status=status,bar=chart[1]['verified_h1'].get(h))
                                for h,status in issues.items()})
            quotes.append(current)
        for hour in london:
            left=hour*rev.MINUTE
            streams=[]
            for data in quotes:
                first,last=data[0].searchsorted([left,left+2*rev.HOUR])
                streams.append(tuple(v[first:last] for v in data))
            for mode,rows in results.items():
                legacy=mode=='history_only'
                wick=mode in ('wick','discovery')
                zones=rev.contexts(*charts,hour,legacy=legacy,structure=mode in ('structure','momentum','persistence'),
                                   paired=mode in ('paired','discovery'),wick=wick)
                if not zones:
                    rows.append(dict(hour=hour,state=rev.context_reason(*charts,hour)))
                    continue
                row=rev.inspect(zones,hour,*streams,legacy=legacy,wick=wick)
                if discovery and 'signal_ms' in row:
                    prefix=[tuple(v[:q[0].searchsorted(row['signal_ms'],side='right')] for v in q)
                            for q in streams]
                    if rev.inspect(zones,hour,*prefix,wick=wick)!=row:
                        raise ValueError(f'Non-causal {mode} event at {hour}')
                if mode=='candidate':
                    row=rev.entry_decision(row)
                elif mode in ('structure','momentum','persistence'):
                    row=rev.structure_decision(row,streams[1])
                    if mode in ('momentum','persistence'):
                        row=rev.momentum_decision(row,streams[0])
                    if mode=='persistence':
                        row=history.decide(row,*streams)
                if row['state']=='SIGNAL':
                    row=rev.simulate(row,streams[0],history=history)
                    if row['state'] in ('PENDING','OPEN'):
                        raise ValueError('Truncated tick replay on '+str(day))
                rows.append(dict(row,zones=len(zones)))
        if persistence:
            history.add(day,quotes)
        if day.day==1 and day.month in (1,7):
            print(day,len(results[modes[-1]]),flush=True)
    index['sources']=archive.sources
    return results,coverage,restored


def summarize(records,end):
    frame=pd.DataFrame([r for r in records if 'reason' in r])
    if frame.empty:
        frame=pd.DataFrame(columns=['minute','closed_ms','reason','net_r','stress_cost','extra_slip_r'])
    result,trades,qualified=evaluate(frame,wf.windows(end))
    result.update(counts=dict(Counter(r['state'] for r in records)),
                  target_fills=int(trades.reason.eq(2).sum()),
                  filters=dict(Counter(r['filter'] for r in records if 'filter' in r)),
                  armed=sum('armed_ms' in r for r in records),
                  exposure_veto=len(frame)-len(trades))
    return result,trades,qualified


def study(demo=False,*,candidate=False,structure=False,momentum=False,persistence=False,discovery=False):
    index=read(ROOT/'index.json')
    if demo:
        index=dict(start=index['start'],end=index['end'],feed=DEMO)
    version=(rev.DISCOVERY if discovery else rev.PERSISTENCE if persistence else rev.MOMENTUM if momentum else rev.STRUCTURE if structure
             else rev.CANDIDATE if candidate else rev.VERSION)
    results,coverage,restored=replay(index,demo,candidate=candidate,structure=structure,
                                     momentum=momentum,persistence=persistence,discovery=discovery)
    *comparisons,mode=results
    records=results[mode]
    result,trades,qualified=summarize(records,index['end'])
    if not demo and ft.inventory_id(index)!=ft.inventory_id(read(ROOT/'index.json')):
        raise ValueError('Inventory changed during evaluation')
    base=ROOT/'reversals'/version
    if demo:
        base=base/'demo'
    folder=base/uuid4().hex
    folder.mkdir(parents=True)
    save(folder/'source.json',index)
    save(folder/'attempts.json',records)
    save(folder/'coverage.json',restored)
    for comparison in comparisons:
        control,baseline,_=summarize(results[comparison],index['end'])
        save(folder/(comparison+'.json'),results[comparison])
        baseline.to_csv(folder/(comparison+'.csv'),index=False)
        result[comparison]=control
    if discovery:
        original=ROOT/'reversals'/rev.VERSION/('demo' if demo else '')
        prior=read(original/'latest.json')
        for new,old in [('revised.json','attempts.json'),('revised.csv','diagnostic.csv')]:
            if digest(folder/new)!=prior['files'][old]:
                raise ValueError('Detector control changed: '+new)
        result['baseline_run']=prior['run']
    trades.to_csv(folder/'diagnostic.csv',index=False)
    qualified.to_csv(folder/'qualified.csv',index=False)
    files={p.name:digest(p) for p in folder.iterdir()}
    result.update(version=version,run=folder.name,start=index['start'],end=index['end'],
                  feed=index['feed'],target_r=rev.TARGET,coverage=coverage,files=files,
                  order_authority=False,rule_only=True)
    save(folder/'report.json',result)
    save(base/'latest.json',result)
    print(folder,result['counts'],result['five_year'],result['qualified_months'],result['passed'])


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo',action='store_true')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--candidate',action='store_true')
    mode.add_argument('--structure',action='store_true')
    mode.add_argument('--momentum',action='store_true')
    mode.add_argument('--persistence',action='store_true')
    mode.add_argument('--discovery',action='store_true')
    args=parser.parse_args()
    study(args.demo,candidate=args.candidate,structure=args.structure,momentum=args.momentum,
          persistence=args.persistence,discovery=args.discovery)
