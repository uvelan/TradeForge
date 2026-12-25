"""Causal five-year walk-forward study. No live model writes or order submission."""
from contextlib import closing
from datetime import date, timedelta
import sqlite3
from uuid import uuid4

import lightgbm as lgb
import numpy as np
import pandas as pd

from scripts import ai_search as search, ai_risk as risk, ai_entries as entries
from scripts import ai_daily_fit as daily
from scripts.ai_execution import REASONS
from scripts.ai_features import check_index, inventory_id
from scripts.ai_feed_replay import project
from scripts.ai_history import ROOT, digest, save
from scripts.ai_opportunities import EXITS, FAMILIES
from scripts.ai_replication import read, export
from scripts.ai_selector import PAIRS, REGIMES, classify, ledger
from scripts.ai_train import GROUPS, EPOCH, now

YEARS=3
QUARTERS=YEARS*4
LIMIT=120000
MINUTE=1440


def stamp(day):
    return str(EPOCH+timedelta(days=int(day)))


def windows(end):
    """Three adjacent 365-day blocks, each divided into 12 non-overlapping tests."""
    stop=(date.fromisoformat(end)-EPOCH).days+1
    start=stop-365*YEARS
    return [start+i*365//12 for i in range(12*YEARS+1)]


def between(frame,start,stop):
    return frame.loc[(frame.minute>=start*MINUTE)&(frame.minute<stop*MINUTE)
                     &(frame.deadline<=stop*MINUTE)]


def samples(past,first,*,include_gaps=False):
    """Train on expanding history, calibrate scores on 90 days, reserve a year for selection."""
    if (past.minute>=first*MINUTE).any() or (past.deadline>first*MINUTE).any():
        raise ValueError('Training crosses the test boundary')
    good=(past.reason0!=4)&(past.reason1!=4)
    if include_gaps:
        good=pd.Series(True,index=past.index)
    train=past.loc[good&(past.deadline<=(first-455)*MINUTE)]
    if len(train)>LIMIT:
        # Sample whole timestamp groups so that FX ranking still compares simultaneous setups.
        times=np.sort(train.minute.unique())
        n=max(1,round(len(times)*LIMIT/len(train)))
        keep=np.random.default_rng(1729).choice(times,n,replace=False)
        train=train.loc[train.minute.isin(keep)]
    early=between(past.loc[good],first-455,first-365)
    return train.copy(),early.copy()


def make_experts(past,first,mode,path,*,learner=search):
    train,early=samples(past,first,include_gaps=getattr(learner,'PENALIZE_GAPS',False))
    if min(len(train),len(early))<100:
        return {},None
    regimes=classify(train,np.ones(len(train),dtype=bool))
    project(early,regimes)
    valid=between(past,first-365,first).copy()
    project(valid,regimes)
    experts={}
    for method,exit_id in learner.LEARNERS:
        key=f'{method}-{exit_id}'
        file=path/(key+'.txt')
        spec=learner.fit(train,early,mode,method,exit_id,file)
        if digest(file)!=spec['sha256']:
            raise ValueError('Fitted model was modified')
        model=lgb.Booster(model_file=str(file))
        seed=learner.decisions(model,spec,early)
        raw=learner.decisions(model,spec,valid)
        raw['spread_ratio']=valid.loc[raw.index,'spread_ratio']
        # Prior completed UTC days alone contribute to the rolling score correction.
        ranked=risk.current_tail(risk.evidence(raw,seed))
        experts[key]=dict(model=model,spec=spec,history=raw,ranked=ranked,learner=learner,
                          cutoffs=[max(0.,float(seed.score.quantile(q))) for q in (.995,.999)])
    save(path/'fit.json',dict(first=stamp(first),train=len(train),early=len(early),
         train_end=stamp(first-455),validation=stamp(first-365),regimes=regimes,
         models={k:dict(spec=e['spec'],cutoffs=e['cutoffs']) for k,e in experts.items()}))
    return experts,regimes


def select(experts,first,gold):
    candidates=[]
    for key,expert in experts.items():
        ranked=expert['ranked']
        if (ranked.minute>=first*MINUTE).any():
            raise ValueError('Selection includes future trades')
        valid=ranked.loc[ranked.minute>=(first-365)*MINUTE]
        for profile in search.PROFILES:
            pool=search.profile(valid,profile)
            for cutoff in sorted(set(expert['cutoffs'])):
                trades=risk.book(pool,cutoff,stable=True,gold=gold)
                candidates.append(dict(key=key,profile=profile,cutoff=cutoff,
                                       **search.measure(trades,first-365)))
    return max(candidates,key=search.quality),candidates


def advance(expert,period):
    """Append the next block only after its selection is recorded on disk."""
    raw=expert.get('learner',search).decisions(expert['model'],expert['spec'],period)
    raw['spread_ratio']=period.loc[raw.index,'spread_ratio']
    history=expert['history']
    # 90 days of errors plus 42 days for the rolling score floor.
    history=history.loc[history.minute>=raw.minute.min()-135*MINUTE]
    scored=risk.current_tail(risk.evidence(raw,history))
    expert['history']=pd.concat([history,raw])
    expert['ranked']=pd.concat([expert['ranked'],scored])
    return scored


def book(pools,gold):
    # Carry positions, cooldown and week-to-date losses across refits.
    if not pools:
        return pd.DataFrame(columns=['minute','reason','net_r','stress_cost','extra_slip_r'])
    return risk.book(pd.concat(pools,ignore_index=True),0.,stable=True,gold=gold)


def stats(trades):
    priced=trades.loc[trades.reason!=4]
    r=priced.net_r.to_numpy(dtype=float)
    curve=np.r_[0.,np.cumsum(r)]
    return dict(trades=len(r),unpriced=len(trades)-len(r),net_r=float(curve[-1]),
                stress_r=float((r-priced.stress_cost.to_numpy(dtype=float)).sum()),
                drawdown_r=float((np.maximum.accumulate(curve)-curve).max()))


def assess(trades,dates):
    years=[]
    for start in dates[:-1:12]:
        sample=trades.loc[(trades.minute>=start*MINUTE)&(trades.minute<(start+365)*MINUTE)]
        years.append(dict(start=stamp(start),**search.measure(sample,start)))
    result=stats(trades)
    result.update(years=years,passed=bool(len(years)==YEARS and all(y['passed'] for y in years)
                                          and result['drawdown_r']<=search.MAX_DD))
    return result


def audit(root,index,folder,name,symbols,trades,diagnostic):
    trades=trades.copy()
    trades['priced']=trades.reason!=4
    trades['diagnostic_only']=diagnostic
    priced=trades.loc[trades.priced].copy()
    ledger(root,index,symbols,priced,search.COSTS)
    if len(priced):
        if not np.allclose(priced.net_r-priced.stress_cost,priced.stress_r,atol=1e-5):
            raise ValueError('Stress costs differ from quote replay')
        for col in ('entry','stop','target','exit','risk','slip_bps','fee_bps','stress_bps','stress_r'):
            trades[col]=priced[col]
    for key,labels in [('symbol',symbols),('pair',PAIRS),('strategy',FAMILIES+('Chart retest',)),('regime',REGIMES),
                       ('manage',EXITS),('reason',REASONS)]:
        trades[key+'_name']=trades[key].map(dict(enumerate(labels)))
    target=folder/name
    target.mkdir(exist_ok=True,parents=True)
    trades.to_parquet(target/'trades.parquet',index=False)
    save(target/'evaluation.json',dict(trades_sha256=digest(target/'trades.parquet'),**stats(trades)))


def walk(root,index,folder,name,symbols,rows,dates,state,publish,*,learner=search):
    mode=entries.kind(symbols)
    gold=mode==entries.GOLD
    all_pools=[]
    passed_pools=[]
    for q in range(QUARTERS):
        i=3*q
        start=dates[i]
        path=folder/name/stamp(start)
        path.mkdir(parents=True,exist_ok=True)
        past=rows.loc[(rows.minute<start*MINUTE)&(rows.deadline<=start*MINUTE)]
        experts,regimes=make_experts(past,start,mode,path,learner=learner)
        del past
        state['fits']+=len(experts)
        for j in range(i,i+3):
            a,b=dates[j:j+2]
            record=dict(start=stamp(a),end=stamp(b-1))
            if experts:
                winner,trials=select(experts,a,gold)
                save(path/(stamp(a)+'.json'),dict(winner=winner,trials=trials))
                state['checks']+=len(trials)
                record.update(model=winner['key'],profile=winner['profile'],eligible=winner['passed'])
                period=between(rows,a,b).copy()
                if len(period):
                    project(period,regimes)
                    for k,expert in experts.items():
                        ranked=advance(expert,period)
                        if k==winner['key']:
                            pool=search.profile(ranked,winner['profile'])
                            pool=pool.loc[pool.score>=winner['cutoff']].copy()
                            pool['fold']=j
                            all_pools.append(pool)
                            if winner['passed']:
                                passed_pools.append(pool)
            else:
                record.update(eligible=False,skipped='insufficient history')
            state['folds'].append(record)
        state['diagnostic']=stats(book(all_pools,gold))
        state['validated']=stats(book(passed_pools,gold))
        publish()
        print(name,q+1,state['fits'],state['diagnostic']['trades'],flush=True)
        del experts
    finish(root,index,folder,name,symbols,dates,state,all_pools,passed_pools,publish)


def finish(root,index,folder,name,symbols,dates,state,all_pools,passed_pools,publish):
    gold=entries.kind(symbols)==entries.GOLD
    for key,pools in [('diagnostic',all_pools),('validated',passed_pools)]:
        trades=book(pools,gold)
        state[key]=assess(trades,dates)
        for j,record in enumerate(state['folds']):
            record[key]=stats(trades.loc[(trades.minute>=dates[j]*MINUTE)&(trades.minute<dates[j+1]*MINUTE)])
        if pools:
            audit(root,index,folder/key,name,symbols,trades,key=='diagnostic')
    state['passed']=state['validated']['passed']
    state['stage']='Passed' if state['passed'] else 'Rejected'
    publish()


def daily_walk(root,index,folder,name,symbols,rows,dates,state,publish):
    # These models are refitted from daily sufficient statistics. A vectorized
    # historical pass produces the same predictions as appending days one at a time.
    gold=entries.kind(symbols)==entries.GOLD
    path=folder/name
    path.mkdir(parents=True,exist_ok=True)
    pools={days:daily.signals(rows,days) for days in daily.HORIZONS}
    state['days']=int((rows.minute//MINUTE).nunique())
    state['fits']=state['days']*len(pools)
    all_pools=[]
    passed_pools=[]
    for i,(start,end) in enumerate(zip(dates,dates[1:])):
        history={d:pool.loc[(pool.minute>=(start-365)*MINUTE)&(pool.minute<start*MINUTE)]
                 for d,pool in pools.items()}
        winner,trials=daily.choose(history,start,gold)
        save(path/(stamp(start)+'.json'),dict(winner=winner,trials=trials))
        record=dict(start=stamp(start),end=stamp(end-1),eligible=False)
        state['checks']+=len(trials)
        if winner:
            pool=pools[winner['days']]
            sample=pool.loc[(pool.minute>=start*MINUTE)&(pool.minute<end*MINUTE)&
                            (pool.score>=winner['cutoff'])]
            selected=search.profile(sample,winner['profile']).copy()
            selected['fold']=i
            all_pools.append(selected)
            if winner['passed']:
                passed_pools.append(selected)
            record.update(model=str(winner['days'])+' days',profile=winner['profile'],eligible=winner['passed'])
        state['folds'].append(record)
        if i%3==2:
            state['diagnostic']=stats(book(all_pools,gold))
            state['validated']=stats(book(passed_pools,gold))
            publish()
    finish(root,index,folder,name,symbols,dates,state,all_pools,passed_pools,publish)


def export_run(folder,job):
    for key in ('diagnostic','validated'):
        out=folder/key
        out.mkdir(exist_ok=True)
        models=[dict(name=name,stage='Complete') for name in GROUPS
                if (out/name/'evaluation.json').exists()]
        export(out,dict(test=job['test'],end=job['end'],models=models))


def run(root=ROOT,resume=False):
    base=root/'walk-forward'
    cache=base/'setups'
    with closing(sqlite3.connect(root/'lease.sqlite3',timeout=0)) as lease:
        lease.execute('BEGIN IMMEDIATE')
        index=read(root/'index.json')
        check_index(index)
        dates=windows(index['end'])
        status=base/'current.json'
        if resume:
            job=read(status)
            if inventory_id(read(base/job['run']/'source.json'))!=inventory_id(index):
                raise ValueError('Archive changed during walk-forward study')
            if job['complete'] and 'daily_models' in job:
                return job
            job.pop('passed',None)
            job.update(running=True,error=None,complete=False)
        else:
            job=dict(run=uuid4().hex,started=now(),running=True,complete=False,
                     start=index['start'],test=stamp(dates[0]),end=index['end'],
                     target_r=2,max_dd=search.MAX_DD,periods=len(dates)-1,models=[])
        folder=base/job['run']
        save(folder/'source.json',index)
        def publish():
            job['updated']=now()
            save(folder/'summary.json',job)
            save(status,job)
        publish()
        try:
            refresh=not (cache/'source.json').exists() or inventory_id(read(cache/'source.json'))!=inventory_id(index)
            for name,symbols in GROUPS.items():
                old=next((m for m in job['models'] if m['name']==name),None)
                daily_rows=job.setdefault('daily_models',[])
                prior_daily=next((m for m in daily_rows if m['name']==name),None)
                if old and 'passed' in old and prior_daily and 'passed' in prior_daily:
                    continue
                if old and 'passed' not in old:
                    job['models'].remove(old)
                    old=None
                if not old:
                    state=dict(name=name,stage='Preparing',fits=0,checks=0,folds=[])
                    job['models'].append(state)
                if prior_daily:
                    daily_rows.remove(prior_daily)
                online=dict(name=name,stage='Preparing',fits=0,checks=0,folds=[])
                daily_rows.append(online)
                publish()
                begin=date.fromisoformat(index['start'])
                if refresh or not (cache/name/'dataset.json').exists():
                    search.prepare(root,index,symbols,cache/name,begin,search.COSTS,lambda **v:None,balanced=True)
                rows=search.load_rows(root,index,cache/name,symbols,begin)
                if not old:
                    state.update(stage='Retraining',rows=len(rows))
                    publish()
                    walk(root,index,folder,name,symbols,rows,dates,state,publish)
                online.update(stage='Retraining',rows=len(rows))
                publish()
                daily_walk(root,index,folder/'daily',name,symbols,rows,dates,online,publish)
                print(name,'daily',online['diagnostic']['trades'],flush=True)
                del rows
            save(cache/'source.json',index)
            export_run(folder,job)
            export_run(folder/'daily',job)
            job.update(complete=True,passed=any(
                len(job[key])==len(GROUPS) and all(m['passed'] for m in job[key])
                for key in ['models','daily_models']))
            return job
        except Exception as exc:
            job['error']=str(exc)[:180]
            raise
        finally:
            job['running']=False
            publish()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume',action='store_true')
    job=run(resume=parser.parse_args().resume)
    print(job['run'],job['passed'])
