"""Score two frozen Exness selectors on separate, aligned MetaQuotes demo candles."""
from datetime import date
import argparse
from uuid import UUID

from scripts import boosting
import numpy as np
import pandas as pd

from scripts.ai_cross_feed import LEGACY, SPRING, FIRST, LAST, START_TEST, FEED
from scripts.ai_execution import Costs
from scripts.ai_history import ROOT, DAY, SYMBOLS, save
from scripts.ai_replication import read, export, summary
from scripts.ai_train import EPOCH, GROUPS
from scripts.ai_policy_data import prepare
from scripts.ai_selector import rank, replay
from scripts import ai_risk, ai_entries


def verify(index,window=LEGACY):
    _,first,last,test=window
    expected={(symbol,str(first+7*n*DAY)) for n in range((last-first).days//7+1) for symbol in SYMBOLS}
    actual={(part['symbol'],part['month']) for part in index['done'] if part['feed']==FEED}
    if (index['feed']!=FEED or index['errors'] or index['running'] or actual!=expected
            or len(expected)!=len(index['done']) or index['test']!=str(test)
            or index['start']!=str(first) or index['end']!=str(last) or index['total']!=len(expected)):
        raise ValueError('Missing weeks, wrong comparison window or changed source')


def project(rows,regimes):
    x=np.column_stack([np.log(rows.speed.clip(.1,10)),rows.efficiency]).astype('float64')
    z=(x-regimes['mean'])/regimes['scale']
    centers=np.asarray(regimes['centers'])
    rows['regime']=(np.sum(centers**2,axis=1)-2*(z@centers.T)).argmin(axis=1)


def score(run,index,window=LEGACY):
    base,first,last,test=window
    source=ROOT/'training'/run
    job=read(source/'run.json')
    if (job['engine'] not in ('strategy-v4','strategy-v5','strategy-v6') or job['running'] or job['target_r']!=2
            or date.fromisoformat(job['test'])>first):
        raise ValueError('Comparison requires a frozen 2R policy trained before the independent feed')
    if job.get('model_format') != boosting.FORMAT:
        raise ValueError('Retrain the legacy policy with XGBoost before scoring')
    balanced=job['engine'] in ('strategy-v5','strategy-v6')
    report=dict(run=run,engine=job['engine'],start=str(first),test=str(test),end=str(last),models=[])
    out=base/'scores'/run
    out.mkdir(parents=True,exist_ok=True)
    save(out/'source.json',index)
    for name,symbols in GROUPS.items():
        folder=out/name
        origin=source/name
        meta=read(origin/'evaluation.json')
        entry=meta.get('entry')
        if (entry or {}).get('kind')!=(ai_entries.kind(symbols) if job['engine']=='strategy-v6' else None):
            raise ValueError('Missing or incorrect entry model')
        choice=meta['holdout']
        if read(origin/'dataset.json')['symbols']!=list(symbols) or meta.get('balanced',False)!=balanced:
            raise ValueError('Model identity or symbol order mismatch')
        scope=','.join(symbols)
        model=boosting.load(origin/'model.ubj',meta['model_sha256'],scope=scope)
        exits=boosting.load(origin/'exit.ubj',meta['exit_sha256'],scope=scope)
        if model.feature_name()!=meta['inputs'] or exits.feature_name()!=meta['inputs']:
            raise ValueError('Feature order changed')
        if choice['management']!='Adaptive':
            exits=None
        prepare(base,index,symbols,folder,first,Costs(),lambda **v:print(name,v,flush=True),balanced=balanced)
        frame=pd.concat([ai_risk.enrich(base,index,folder/(s+'.parquet'),s) for s in symbols],ignore_index=True)
        frame=frame.loc[ai_risk.admissible(frame)].reset_index(drop=True)
        if entry and entry['kind']!=ai_entries.GOLD:
            ai_entries.relative(frame,base,index,symbols)
            frame=frame.dropna(subset=ai_entries.RELATIVE).reset_index(drop=True)
        project(frame,meta['regimes'])
        raw=rank(model,exits,frame,stable=True,entry=entry)
        best=ai_risk.current_tail(ai_risk.evidence(raw)) if balanced else ai_risk.recent_penalty(raw)
        best=best[best.minute>=(test-EPOCH).days*1440]
        if not (raw.minute>=(test-EPOCH).days*1440).any():
            raise ValueError('Insufficient independent opportunities')
        results=replay(base,index,folder,symbols,Costs(),best,choice['cutoff'],choice['eligible'],
                       choice['management'],choice['sufficient'],True,True,
                       {k:v for k,v in meta.items() if k not in ('holdout','monthly','trades_sha256')})
        report['models'].append(dict(name=name,stage='Complete',symbols=list(symbols),**results))
    export(out,report)
    save(out/'run.json',report)
    return report


def run(prior,updated,window=LEGACY):
    base,first,last,test=window
    index=read(base/'index.json')
    verify(index,window)
    before=score(prior,index,window)
    after=score(updated,index,window)
    result=dict(start=str(first),test=str(test),end=str(last),feed=FEED,target_r=2,
                validation=read(ROOT/'training'/updated/'run.json')['validation'],
                prior_engine=before['engine'],engine=after['engine'],control_id=prior,run=updated,
                ticks=sum(r['ticks'] for r in index['done']),bars=sum(r['bars'] for r in index['done']),
                missing=sum(len(r['missing']) for r in index['done']),
                previous=summary(before),updated=summary(after))
    save(base/'comparison.json',result)
    for name,m in result['updated'].items():
        print(name,m['trades'],m['eligible'],m['total_r'],m['drawdown_r'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior',type=lambda x:UUID(x).hex)
    parser.add_argument('--spring',action='store_true')
    args=parser.parse_args()
    run(args.prior,read(ROOT/'training'/'latest.json')['run'],SPRING if args.spring else LEGACY)
