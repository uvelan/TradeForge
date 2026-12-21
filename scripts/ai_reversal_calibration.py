"""Out-of-time price-path diagnostics only. No trade signals or validation credit."""
from datetime import date

import numpy as np
import pandas as pd

from scripts import ai_reversal as rev, ai_reversal_forecast as model, ai_reversal_study as study
from scripts.ai_history import ROOT, digest, save
from scripts.ai_replication import read


def probe(day,quotes,history):
    # Fixed daily time. Use only the preceding ten minutes to set the direction
    # and price barriers. This is a forecast benchmark, not a reversal entry.
    start=rev.hours(day)[0]*rev.MINUTE
    at=start+90*rev.MINUTE
    t,b,a=quotes[0]
    moves=model.movements(quotes[0],at)
    if moves is None or not moves[0].sum():
        return None
    side=1 if moves[0].sum()>0 else -1
    i=int(t.searchsorted(at-10*rev.MINUTE))
    j=int(t.searchsorted(at,side='right'))-1
    stop=side*(int((side*b[i:j+1]).min())-rev.SLIP)
    bid,ask=int(b[j]),int(a[j])
    if side*((bid if side==1 else ask)-stop)<=0:
        return None
    signal=dict(side=side,signal_ms=at,signal_bid=bid,signal_ask=ask,stop=stop,state='SIGNAL')
    row=rev.momentum_decision(signal,quotes[0])
    estimate=history.decide(row,*quotes)
    if 'history_rate' not in estimate:
        return None
    result=model.outcome(quotes[0],at,rev.deadline_ms(signal),model.geometry(signal,bid,ask))
    if result is None:
        return None
    return dict(day=str(day),side=side,forecast=estimate['history_rate'],
                clock=estimate['clock_rate'],target=result[0],stop=result[1],
                supported=estimate['history_verdict']=='SUPPORTED')


def scores(frame):
    if frame.empty:
        return dict(samples=0)
    result=dict(samples=len(frame),targets=int(frame.target.sum()),observed=float(frame.target.mean()))
    for col in ('forecast','clock'):
        result[col+'_mean']=float(frame[col].mean())
        result[col+'_brier']=float(((frame[col]-frame.target)**2).mean())
    return result


def check(demo):
    base=ROOT/'reversals'/rev.PERSISTENCE/('demo' if demo else '')
    report=read(base/'latest.json')
    folder=base/report['run']
    if digest(folder/'source.json')!=report['files']['source.json']:
        raise ValueError('Source mismatch')
    idx=read(folder/'source.json')
    archive=study.DemoArchive() if demo else study.Archive(idx)
    first=date.fromisoformat(report['folds'][0]['start'])
    last=date.fromisoformat(report['end'])
    history=model.History()
    rows=[]
    for d in study.source.dates(first-model.WINDOW,last):
        if d.weekday()>=5:
            continue
        quotes=[archive.quotes(s,d) for s in (rev.SYMBOL,rev.PEER)]
        if d>=first:
            result=probe(d,quotes,history)
            if result is not None:
                rows.append(result)
        history.add(d,quotes)
    df=pd.DataFrame(rows,columns=['day','side','forecast','clock','target','stop','supported'])
    output=base/'diagnostics'/folder.name
    output.mkdir(parents=True,exist_ok=True)
    df.to_csv(output/'probes.csv',index=False)
    audit=dict(feed=idx['feed'],run=folder.name,order_authority=False,
               first=str(first),end=str(last),sha256=digest(output/'probes.csv'),
               scores=scores(df),supported=scores(df[df.supported.eq(True)]))
    save(output/'probes.json',audit)
    print(audit)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo',action='store_true')
    check(parser.parse_args().demo)
