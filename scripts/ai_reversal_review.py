"""Reconcile both v2 ledgers and attribute losses. Post-entry data stays offline."""
import argparse
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

from scripts import ai_reversal as rev, ai_reversal_study as study
from scripts.ai_history import ROOT, digest, save
from scripts.ai_replication import read

BASE = ROOT / 'reversals' / 'london-reversal-2'
RUNS = {'Exness': BASE / '31342b0262f542409e2ef688a00f1a6c',
        'Demo': BASE / 'demo' / '875a938b71db42488f6a8f305d04ccf2'}
OUTPUT = ROOT / 'reversals' / 'loss-review-v2'


def utc(ms):
    return datetime.fromtimestamp(ms/1000, UTC).isoformat(timespec='milliseconds')


def path_metrics(r, stream):
    """Measure liquidation value through the first real exit, including quote ties."""
    t,bid,ask=stream
    side=r['side']
    i=int(t.searchsorted(r['signal_ms'],side='right'))
    if int(t[i])!=r['filled_ms']:
        raise ValueError('Fill differs from first later quote')
    mark=bid if side==1 else ask
    deadline=(r['minute']+rev.HOLD[5])*rev.MINUTE
    j=min(len(t),int(t.searchsorted(deadline))+1)
    prices=mark[i:j]
    stops=side*(prices-r['stop'])<=0
    hits=side*(prices-r['target'])>=0
    k=int(np.flatnonzero(stops|hits|(t[i:j]>=deadline))[0])
    event='STOP' if stops[k] else 'TARGET' if hits[k] else 'TIME'
    if t[i+k]!=r['closed_ms'] or r['state']!=event or np.any(np.diff(t[i:i+k+1])>rev.MINUTE):
        raise ValueError('Exit path differs from ledger')
    pnl=(side*(prices[:k+1]-r['entry'])-rev.SLIP)/r['risk']
    pnl[-1]=min(rev.TARGET,pnl[-1])
    if abs(pnl[-1]-r['net_r'])>1e-8:
        raise ValueError('R mismatch')
    best=float(pnl.max())
    elapsed=(t[i+k]-t[i])/1000
    after=prices[k+1:]
    reliable=(j>i and t[j-1]>=deadline and np.all(np.diff(t[i+k:j])<=rev.MINUTE))
    later=bool(np.any(side*(after-r['target'])>=0)) if reliable and event=='STOP' else None
    if r['net_r']>=0:
        label='target' if event=='TARGET' else 'profitable time exit'
    elif best>=1:
        label='gave back at least 1R'
    elif best>=.5:
        label='gave back 0.5 to under 1R'
    elif best>0:
        label='positive excursion under 0.5R'
    else:
        label='never above executable breakeven'
    # Same exit timestamps, mid-to-mid comparison only. No hypothetical fill claim.
    mid_change=side*((int(bid[i+k])+int(ask[i+k]))-(int(bid[i])+int(ask[i])))/2
    return dict(path=label,best_r=best,worst_r=float(pnl.min()),
                seconds_to_best=float(t[i+int(pnl.argmax())]-t[i])/1000,
                held_seconds=float(elapsed),later_target_before_deadline=later,
                mid_move_r=mid_change/r['risk'],entry_spread_points=int(ask[i]-bid[i]),
                exit_spread_points=int(ask[i+k]-bid[i+k]),
                short_ask_only_stop=bool(event=='STOP' and side<0 and bid[i+k]<r['stop']),
                slipped_stop_r=max(0.,-1-r['net_r']) if event=='STOP' else 0.)


def review(name,folder,*,structure=False):
    report=read(folder/'report.json')
    for path,sha in report['files'].items():
        if digest(folder/path)!=sha:
            raise ValueError('Changed v2 source')
    index=read(folder/'source.json')
    archive=study.DemoArchive() if name=='Demo' else study.Archive(index)
    rows=read(folder/'attempts.json')
    candidates={r['signal_ms']:r for r in rows if 'reason' in r}
    ledger=pd.read_csv(folder/'diagnostic.csv')
    charts=read(folder/'coverage.json')
    cutoff=study.wf.windows(report['end'])[0]*1440
    if len(ledger)!=report['five_year']['trades'] or not ledger.signal_ms.is_unique:
        raise ValueError('Ledger size or identity mismatch')
    for trade in ledger.itertuples():
        r=candidates[trade.signal_ms]
        for key in ('entry','filled_ms','exit','closed_ms','risk','target','stop','side'):
            if getattr(trade,key)!=r[key]:
                raise ValueError('Trade differs from attempt')
        if abs(r['net_r']-trade.net_r)>1e-8:
            raise ValueError('Outcome mismatch')
        day=datetime.fromtimestamp(r['signal_ms']/1000,UTC).date()
        streams=[]
        histories=[]
        for sym in (rev.SYMBOL,rev.PEER):
            q=archive.quotes(sym,day)
            prev=archive.quotes(sym,day-timedelta(days=1))
            history=rev.minutes(tuple(np.concatenate(parts) for parts in zip(prev,q)))
            history[1]['verified_h1']={h:charts[sym][str(h)]['bar']
                for h in range(r['hour']-720,r['hour'],60) if charts[sym].get(str(h),{}).get('bar')}
            histories.append(history)
            l,j=q[0].searchsorted([r['hour']*rev.MINUTE,r['signal_ms']+1])
            streams.append(tuple(v[l:j] for v in q))
        zones=rev.contexts(*histories,r['hour'])
        original=rev.inspect(zones,r['hour'],*streams)
        if original['state']!='SIGNAL' or any(original[k]!=r[k] for k in ('signal_ms','stop','level','side')):
            raise ValueError('Signal differs on prefix')
        decision=rev.entry_decision(original)
        evidence={}
        if structure:
            plans=rev.contexts(*histories,r['hour'],structure=True)
            prefix=rev.structure_decision(rev.inspect(plans,r['hour'],*streams),streams[1])
            if prefix.get('signal_ms')!=r['signal_ms'] or 'actual_sweep' not in prefix:
                raise ValueError('First break changed')
            evidence=dict(expected_sweep=prefix['expected_sweep'] or 'UNCLEAR',
                          actual_sweep=prefix['actual_sweep'],
                          structure_decision=prefix.get('filter','PERMITTED'),
                          eur_distance=prefix['eur_distance'],gbp_distance=prefix['gbp_distance'],
                          eur_move=prefix['eur_move'],gbp_move=prefix['gbp_move'],
                          prior_extreme=prefix.get('sweep_boundary',0)/1e5 or None,
                          bid_at_break=prefix.get('sweep_bid',0)/1e5 or None)
        stream=archive.quotes(rev.SYMBOL,day)
        filled=rev.simulate(original,stream)
        if filled['state']!=r['state'] or filled['closed_ms']!=r['closed_ms']:
            raise ValueError('Replay mismatch')
        side=r['side']
        anchor_index=2 if side==1 else 1
        refs=[]
        for hist,key in zip(histories,('primary_ref','peer_ref')):
            refs.append(min(side*(rev.hourly(hist,h)[anchor_index]-r[key])
                            for h in range(r['anchor']+60,r['hour'],60)))
        a,b=streams
        pause=(r['signal_ms']-r['armed_ms'])//(5*rev.MINUTE)
        last5=(r['signal_ms']//(5*rev.MINUTE))*5*rev.MINUTE
        last=a[1][a[0]>=last5]
        hour_bars=[rev.hourly(histories[0],r['hour']-60*j) for j in (1,2,3)]
        metrics=path_metrics(r,stream)
        yield dict(feed=name,period='development' if r['minute']<cutoff else 'later',
                   signal_utc=utc(r['signal_ms']),filled_utc=utc(r['filled_ms']),
                   closed_utc=utc(r['closed_ms']),direction='long' if side==1 else 'short',
                   filtered_decision=decision.get('filter','PERMITTED'),
                   **evidence,
                   path=metrics.pop('path'),best_r=metrics.pop('best_r'),
                   worst_r=metrics.pop('worst_r'),
                   entry=r['entry']/1e5,stop=r['stop']/1e5,target=r['target']/1e5,
                   exit=r['exit']/1e5,exit_type=r['state'],net_r=r['net_r'],
                   stressed_r=r['net_r']-r['stress_cost'],risk_points=r['risk'],
                   smt_sweeper='EURUSD' if side*(r['primary_extreme']-r['primary_ref'])<0 else 'GBPUSD',
                   eur_ref_already_broken=refs[0]<0,gbp_ref_already_broken=refs[1]<0,
                   post_sweep_m5=int(pause),gap_age_hours=(r['hour']-r['formed'])//60,
                   recovery_points=int(side*(r['signal_bid']-last[0])),
                   peer_m5_change=int(side*(b[1][-1]-b[1][b[0].searchsorted(last5)]))
                       if b[0][-1]>=last5 else None,
                   h1_room_r=side*(r['opposite']-r['entry'])/r['risk'],
                   required_h1_ranges=abs(r['target']-r['entry'])/np.median([h[1]-h[2] for h in hour_bars]),
                   **metrics)


def compare_structure():
    """Reconcile old and new exposure books rather than just counting signals."""
    batches=[]
    runs={}
    for name,folder in RUNS.items():
        base=ROOT/'reversals'/rev.STRUCTURE
        if name=='Demo':
            base=base/'demo'
        summary=read(base/'latest.json')
        path=base/summary['run']
        if (read(path/'report.json')!=summary or summary['version']!=rev.STRUCTURE
                or summary['feed']!=read(folder/'report.json')['feed']
                or summary['order_authority'] is not False):
            raise ValueError('Unexpected structure replay')
        for filename,sha in summary['files'].items():
            if digest(path/filename)!=sha:
                raise ValueError('Changed replay file')
        runs[name]=path.name
        trades=pd.DataFrame(review(name,folder,structure=True))
        for file,key in [('candidate.csv','filtered'),('diagnostic.csv','structure')]:
            ledger=pd.read_csv(path/file)
            signals=set(utc(v) for v in ledger.signal_ms)
            if not signals.issubset(set(trades.signal_utc)):
                raise ValueError('New exposure requires a separate execution review')
            trades[key+'_filled']=trades.signal_utc.isin(signals)
            if not np.isclose(trades.loc[trades[key+'_filled'],'net_r'].sum(),ledger.net_r.sum()):
                raise ValueError('Different exit returns')
        attempts={utc(r['signal_ms']):r for r in read(path/'attempts.json') if 'actual_sweep' in r}
        for row in trades.itertuples():
            replay=attempts[row.signal_utc]
            if ((replay['expected_sweep'] or 'UNCLEAR')!=row.expected_sweep or
                    replay['actual_sweep']!=row.actual_sweep or
                    replay.get('filter','PERMITTED')!=row.structure_decision):
                raise ValueError('Live prefix disagrees with historical decision')
        batches.append(trades)
    all_rows=pd.concat(batches,ignore_index=True)
    all_rows['case']=np.select(
        [all_rows.filtered_filled & (all_rows.net_r<0),~all_rows.filtered_filled & (all_rows.net_r>0)],
        ['remaining loss','excluded winner'],default='comparison')
    focus=all_rows.loc[all_rows.case!='comparison']
    output=ROOT/'reversals'/'structure-review'
    output.mkdir(parents=True,exist_ok=True)
    files={}
    for key,frame in [('all',all_rows),('cases',focus)]:
        file=output/(key+'.csv')
        frame.to_csv(file,index=False,float_format='%.8f')
        files[file.name]=digest(file)
    save(output/'audit.json',dict(runs=runs,original={k:v.name for k,v in RUNS.items()},files=files))
    print(focus.groupby(['case','feed','structure_decision']).net_r.agg(['size','sum']))


def prior_move(stream,at,side,needed,buffer):
    """Offline context only. Did a same-clock move cover the proposed distance?"""
    t,b,a=stream
    start=int(t.searchsorted(at,side='right'))-1
    deadline=(at//rev.MINUTE+rev.HOLD[5])*rev.MINUTE
    end=int(t.searchsorted(deadline))
    if (start<0 or end>=len(t) or at-t[start]>rev.FRESH
            or np.any(np.diff(t[start:end+1])>rev.MINUTE)):
        return None
    mark=b if side==1 else a
    move=side*(mark[start:end+1]-mark[start])
    hit=np.flatnonzero((move>=needed)|(move<=-buffer))
    return int(bool(len(hit)) and move[hit[0]]>=needed)


def compare_momentum():
    """Audit every retained and rejected Structure execution, including losers."""
    output=ROOT/'reversals'/'momentum-review'
    output.mkdir(parents=True,exist_ok=True)
    records=[]
    runs={}
    for name in RUNS:
        root=ROOT/'reversals'
        demo=name=='Demo'
        extra='demo' if demo else ''
        base=root/rev.MOMENTUM/extra
        report=read(base/'latest.json')
        folder=base/report['run']
        prior=root/rev.STRUCTURE/extra
        control=read(prior/'latest.json')
        if (report!=read(folder/'report.json') or report['version']!=rev.MOMENTUM
                or report['order_authority'] is not False or report['feed']!=control['feed']
                or report['feed']!=read(RUNS[name]/'report.json')['feed']):
            raise ValueError('Invalid study source')
        for filename,sha in report['files'].items():
            if digest(folder/filename)!=sha:
                raise ValueError('Study changed')
        for filename,source in [('structure.csv','diagnostic.csv'),('structure.json','attempts.json')]:
            if digest(folder/filename)!=digest(prior/control['run']/source):
                raise ValueError('Structure baseline changed')
        runs[name]=dict(benchmark=control['run'],pace=folder.name)
        index=read(folder/'source.json')
        archive=study.DemoArchive() if demo else study.Archive(index)
        attempts={r['signal_ms']:r for r in read(folder/'attempts.json') if 'signal_ms' in r}
        old={r['signal_ms']:r for r in read(folder/'structure.json') if 'reason' in r}
        original=pd.read_csv(folder/'structure.csv')
        revised=pd.read_csv(folder/'diagnostic.csv')
        taken=set(revised.signal_ms)
        if not taken.issubset(set(original.signal_ms)):
            raise ValueError('Additional exposure requires separate review')
        for stamp in original.signal_ms:
            r=old[stamp]
            new=attempts[stamp]
            day=datetime.fromtimestamp(stamp/1000,UTC).date()
            stream=archive.quotes(rev.SYMBOL,day)
            # Recompute with the future removed and without the recorded exit data.
            left,right=stream[0].searchsorted([r['hour']*rev.MINUTE,stamp])
            prefix=tuple(v[left:right] for v in stream)
            signal={key:r[key] for key in ('signal_ms','signal_bid','signal_ask','side','stop','level','prior_spread')}
            decision=rev.momentum_decision(dict(signal,state='SIGNAL'),prefix)
            if decision['state']=='SIGNAL':
                decision=rev.simulate(decision,stream)
            if any(decision.get(k)!=new.get(k) for k in ('state','filter','pace1','pace5','pace10',
                    'required_pace','fill_required_pace','needed_points','filled_ms','net_r')):
                raise ValueError('Momentum replay depends on later quotes')
            metrics=path_metrics(r,stream)
            # Match the London offset, direction and frozen executable distances.
            # No comparison path enters strategy decisions or validation counts.
            history=[]
            offset=stamp-rev.hours(day)[0]*rev.MINUTE
            mark=r['signal_bid'] if r['side']==1 else r['signal_ask']
            buffer=r['side']*(mark-r['stop'])
            earlier=day
            while len(history)<100 and earlier>date.fromisoformat(index['start']):
                earlier-=timedelta(days=1)
                if earlier.weekday()>=5:
                    continue
                at=rev.hours(earlier)[0]*rev.MINUTE+offset
                if 'needed_points' not in new:
                    break
                hit=prior_move(archive.quotes(rev.SYMBOL,earlier),at,r['side'],new['needed_points'],buffer)
                if hit is not None:
                    history.append(hit)
            evidence={k:new.get(k) for k in ('pace1','pace5','pace10','required_pace','fill_required_pace',
                      'pace_ratio','needed_points','residual_points')}
            records.append(dict(feed=name,signal_utc=utc(stamp),direction='long' if r['side']==1 else 'short',
                structure_exit=r['state'],net_r=r['net_r'],pace_filled=stamp in taken,
                decision=new.get('filter','TAKEN' if stamp in taken else 'EXPOSURE'),
                prior_sessions=len(history),prior_target_first=sum(history),**evidence,
                entry=r['entry']/1e5,stop=r['stop']/1e5,target=r['target']/1e5,exit=r['exit']/1e5,
                filled_utc=utc(r['filled_ms']),closed_utc=utc(r['closed_ms']),**metrics))
        if not np.isclose(sum(x['net_r'] for x in records if x['feed']==name and x['pace_filled']),
                          report['five_year']['net_r']):
            raise ValueError('Ledger failed reconciliation')
    frame=pd.DataFrame(records)
    files={}
    for filename,rows in [('all.csv',frame),('losses.csv',frame[frame.net_r<0])]:
        rows.to_csv(output/filename,index=False,float_format='%.8f')
        files[filename]=digest(output/filename)
    save(output/'audit.json',dict(runs=runs,files=files))
    print(frame.groupby(['feed','pace_filled','structure_exit']).net_r.agg(['size','sum']))


def compare_persistence():
    """Join predictions to the complete Structure ledger, including pace vetoes."""
    from scripts.ai_reversal_forecast import WINDOW, NEIGHBORS
    base=ROOT/'reversals'
    output=base/'persistence-review'
    source=base/'momentum-review'
    audit=read(source/'audit.json')
    if digest(source/'all.csv')!=audit['files']['all.csv']:
        raise ValueError('Pace review changed')
    ledger=pd.read_csv(source/'all.csv')
    records=[]
    runs={}
    for name in RUNS:
        suffix='demo' if name=='Demo' else ''
        root=base/rev.PERSISTENCE/suffix
        report=read(root/'latest.json')
        folder=root/report['run']
        control=base/rev.MOMENTUM/suffix/audit['runs'][name]['pace']
        if (report!=read(folder/'report.json') or report['version']!=rev.PERSISTENCE
                or report['order_authority'] is not False or report['target_r']!=3
                or report['feed']!=read(control/'report.json')['feed']):
            raise ValueError('Invalid persistence study')
        for filename,sha in report['files'].items():
            if digest(folder/filename)!=sha:
                raise ValueError('Study changed')
        for filename,original in [('momentum.csv','diagnostic.csv'),('momentum.json','attempts.json')]:
            if digest(folder/filename)!=digest(control/original):
                raise ValueError('Pace baseline changed')
        runs[name]=dict(pace=control.name,persistence=folder.name)
        trades=pd.read_csv(folder/'diagnostic.csv')
        filled=set(trades.signal_ms) if len(trades) else set()
        for r in read(folder/'attempts.json'):
            if 'history_pool' not in r:
                continue
            stamp=r['signal_ms']
            signal=utc(stamp)
            days=r.get('history_days',[])
            day=date.fromisoformat(signal[:10])
            if (len(days)!=len(set(days)) or len(days)!=r['history_count']
                    or len(days) not in (0,NEIGHBORS)
                    or any(not day-WINDOW<=date.fromisoformat(d)<day for d in days)):
                raise ValueError('Invalid historical comparison dates')
            records.append(dict(feed=name,signal_utc=signal,persistence_filled=stamp in filled,
                persistence_decision=r.get('filter',r['state']),
                **{k:r.get(k) for k in ('history_pool','history_count','history_hits','history_stops',
                    'history_rate','history_stress','history_verdict','clock_rate')}))
    frame=ledger.merge(pd.DataFrame(records),on=['feed','signal_utc'],how='left',validate='1:1')
    if frame.history_verdict.isna().any():
        raise ValueError('Incomplete forecast review')
    frame['case']=np.where(frame.pace_filled,np.where(frame.net_r<0,'remaining loss','retained winner'),
                           np.where(frame.net_r>0,'excluded winner','previously avoided loss'))
    cases=frame[frame['case'].isin(['remaining loss','excluded winner'])].sort_values(['case','signal_utc'])
    output.mkdir(parents=True,exist_ok=True)
    files={}
    for filename,rows in [('all.csv',frame),('cases.csv',cases)]:
        rows.to_csv(output/filename,index=False,float_format='%.8f')
        files[filename]=digest(output/filename)
    scores={}
    for key,rows in [('structure',frame),('pace',frame[frame.pace_filled])]:
        valid=rows.dropna(subset=['history_rate'])
        target=valid.structure_exit.eq('TARGET').astype(int)
        scores[key]=dict(samples=len(valid),targets=int(target.sum()),
            **{col:float(((valid[col]-target)**2).mean()) for col in ('history_rate','clock_rate') if len(valid)})
    save(output/'audit.json',dict(runs=runs,files=files,brier=scores,source=audit['files']['all.csv']))
    print(frame.groupby(['case','history_verdict']).net_r.agg(['size','sum']))


def compare_discovery():
    """Reconcile actual fills after exposure and separate new detections from existing ones."""
    base=ROOT/'reversals'/rev.DISCOVERY
    output=base/'review'
    output.mkdir(parents=True,exist_ok=True)
    records=[]
    feeds={}
    for name,original in RUNS.items():
        root=base/('demo' if name=='Demo' else '')
        report=read(root/'latest.json')
        folder=root/report['run']
        if (report!=read(folder/'report.json') or report['version']!=rev.DISCOVERY
                or report['order_authority'] is not False or report['target_r']!=3
                or report['feed']!=read(original/'report.json')['feed']):
            raise ValueError('Discovery study mismatch')
        for filename,sha in report['files'].items():
            if digest(folder/filename)!=sha:
                raise ValueError('Discovery artifact changed')
        for new,old in [('revised.json','attempts.json'),('revised.csv','diagnostic.csv')]:
            if digest(folder/new)!=digest(original/old):
                raise ValueError('Original ledger differs')
        idx=read(folder/'source.json')
        archive=study.DemoArchive() if name=='Demo' else study.Archive(idx)
        old=pd.read_csv(folder/'revised.csv')
        baseline={r['hour']:r for r in read(folder/'revised.json')}
        attempts=read(folder/'attempts.json')
        ledger=pd.read_csv(folder/'diagnostic.csv')
        filled=set(ledger.signal_ms)
        taken=set(old.signal_ms)
        if (len(filled)!=len(ledger) or not ledger.hour.is_unique
                or len(ledger)!=report['five_year']['trades']
                or int(ledger.reason.eq(2).sum())!=report['target_fills']):
            raise ValueError('Fill count mismatch')
        feeds[name]=dict(run=folder.name,removed=[utc(int(s)) for s in sorted(taken-filled)],
                         new=len(filled-taken),retained=len(taken&filled),
                         blocked_targets=sum(r.get('reason')==2 and r['signal_ms'] not in filled for r in attempts))
        for r in attempts:
            if r.get('signal_ms') not in filled:
                continue
            at=r['signal_ms']
            day=datetime.fromtimestamp(at/1000,UTC).date()
            q=archive.quotes(rev.SYMBOL,day)
            other=archive.quotes(rev.PEER,day)
            side=r['side']
            def extreme(stream):
                i,j=stream[0].searchsorted([r['hour']*rev.MINUTE,at+1])
                if stream is q:
                    k=int(stream[0].searchsorted(at))
                    j=k+int(np.flatnonzero(stream[1][k:j]==r['signal_bid'])[0])+1
                return int((side*stream[1][i:j]).min())
            eur,gbp=extreme(q),extreme(other)
            if (eur>=side*r['crt'] or (eur-side*r['primary_ref'])*(gbp-side*r['peer_ref'])>=0
                    or side*(r['signal_bid']-r['level'])<=0
                    or side*r['stop']!=eur-rev.SLIP
                    or side*(r['target']-r['entry'])!=3*r['risk']+rev.SLIP):
                raise ValueError('Sweep, divergence or barrier mismatch')
            check=rev.simulate({k:r[k] for k in ('side','level','signal_ms','stop','prior_spread')},q)
            if any(check.get(k)!=r[k] for k in ('filled_ms','entry','risk','target','closed_ms','net_r','state')):
                raise ValueError('Executable quote mismatch')
            path=path_metrics(r,q)
            mark=r['signal_bid'] if side==1 else r['signal_ask']
            span=abs(r['opposite']-r['crt'])
            records.append(dict(feed=name,signal_utc=utc(at),existing=at in taken,
                original=baseline[r['hour']]['state'],smt=r['smt_source'],
                event='wick' if r.get('wick') else 'completed',side='long' if side>0 else 'short',
                filled_utc=utc(r['filled_ms']),closed_utc=utc(r['closed_ms']),
                entry=r['entry']/1e5,stop=r['stop']/1e5,target=r['target']/1e5,exit=r['exit']/1e5,
                risk_pips=r['risk']/10,required_pips=side*(r['target']-mark)/10,
                prior_range_pips=span/10,target_in_ranges=side*(r['target']-mark)/span,
                outcome=r['state'],net_r=r['net_r'],stress_r=r['net_r']-r['stress_cost'],**path))
        rows=[r for r in records if r['feed']==name]
        if len(rows)!=len(ledger) or not np.isclose(sum(r['net_r'] for r in rows),ledger.net_r.sum()):
            raise ValueError('Ledger mismatch')
    frame=pd.DataFrame(records)
    files={}
    for label,subset in [('all',frame),('added',frame[~frame.existing]),('targets',frame[frame.outcome=='TARGET'])]:
        path=output/(label+'.csv')
        subset.to_csv(path,index=False,float_format='%.8f')
        files[path.name]=digest(path)
    save(output/'audit.json',dict(feeds=feeds,files=files))
    print(feeds)
    print(frame.groupby(['feed','existing','outcome']).net_r.agg(['size','sum']))
    for name,x in frame.groupby('feed'):
        print(name,x[['risk_pips','required_pips','prior_range_pips','target_in_ranges']].median().to_dict(),
              'under 1R',int((x.best_r<1).sum()),'under 2R',int((x.best_r<2).sum()),
              'larger than prior range',int((x.target_in_ranges>1).sum()),
              'later hits',int(x.later_target_before_deadline.eq(True).sum()))


def main():
    OUTPUT.mkdir(exist_ok=True,parents=True)
    frame=pd.DataFrame(row for name,folder in RUNS.items() for row in review(name,folder))
    files={}
    for name,subset in [('all',frame),('losses',frame.loc[frame.net_r<0])]:
        path=OUTPUT/(name+'.csv')
        subset.to_csv(path,index=False,float_format='%.8f')
        files[path.name]=digest(path)
    save(OUTPUT/'audit.json',dict(files=files,source={k:v.name for k,v in RUNS.items()},
                                 trades=len(frame),losses=int((frame.net_r<0).sum())))
    print(OUTPUT,frame.groupby(['feed','path']).net_r.agg(['size','sum']).round(3))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--structure',action='store_true')
    mode.add_argument('--momentum',action='store_true')
    mode.add_argument('--persistence',action='store_true')
    mode.add_argument('--discovery',action='store_true')
    args=parser.parse_args()
    if args.discovery:
        compare_discovery()
    elif args.persistence:
        compare_persistence()
    elif args.momentum:
        compare_momentum()
    elif args.structure:
        compare_structure()
    else:
        main()
