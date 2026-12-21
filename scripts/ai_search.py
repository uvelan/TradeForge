"""Repeatable offline model search. No orders, live model changes or tuning on the test year."""
from contextlib import closing
from dataclasses import asdict
from datetime import date, timedelta
import sqlite3
from uuid import uuid4

import lightgbm as lgb
import numpy as np
import pandas as pd

from scripts import ai_entries as entries, ai_features as ft, ai_risk as risk
from scripts.ai_execution import Costs, charges, HOLD
from scripts.ai_history import ROOT, digest, save
from scripts.ai_opportunities import CATEGORIES, INPUTS, FAMILIES
from scripts.ai_policy_data import prepare, SAMPLING
from scripts.ai_replication import read, export
from scripts.ai_selector import classify, matrix, rank, replay
from scripts.ai_train import GROUPS, EPOCH, now

PROFILES=('full','liquid','short','slow')
LEARNERS=(('native',0),('native',1),('robust',0),('probability',1))
PLAN=[(p,method,exit_id) for p in PROFILES for method,exit_id in LEARNERS]
MAX_DD=10.
COSTS=Costs(target_r=2)


def load_rows(root,index,directory,symbols,validation):
    manifest=read(directory/'dataset.json')
    if str(validation)!=index['start'] and manifest.get('sampling')!=SAMPLING:
        raise ValueError('Regenerate examples with training-only sampling')
    if (manifest['symbols']!=list(symbols) or manifest['costs']!=asdict(COSTS)
            or not manifest['balanced'] or manifest['validation']!=str(validation)):
        raise ValueError('Wrong search dataset')
    parts=[]
    for n,symbol in enumerate(symbols):
        path=directory/(symbol+'.parquet')
        if digest(path)!=manifest['files'][symbol]['sha256']:
            raise ValueError('Setup checksum mismatch')
        t,d=ft.history(root,index,symbol)
        parts.append(executable_rows(pd.read_parquet(path),t,d,n,symbol))
    return with_peers(root,index,symbols,parts)


def executable_rows(frame,t,d,n,symbol):
    rows=risk.context(frame,t,d)
    if not rows.symbol.eq(n).all():
        raise ValueError('Unexpected symbol order')
    # Only enter if the full planned horizon fits before the intraday close.
    close=1195 if symbol.startswith('XA') else 1245
    horizon=rows.pair.map({j:HOLD[w] for j,(_,w) in enumerate(ft.PAIRS)})
    rows=rows[risk.admissible(rows)&(rows.minute%1440+horizon<=close)].copy()
    mid=(d['ask_open'][rows.idx]+d['bid_open'][rows.idx])*.5
    slip,fee=charges(symbol,mid,COSTS)
    extra,commission=charges(symbol,mid,Costs(2.,2.,3.5))
    rows['stress_cost']=(2*(extra-slip)+commission-fee)/(rows.distance+slip+fee)
    return rows


def with_peers(root,index,symbols,parts):
    frame=pd.concat(parts,ignore_index=True)
    if entries.kind(symbols)!=entries.GOLD:
        entries.relative(frame,root,index,symbols)
        frame=frame.dropna(subset=entries.RELATIVE).reset_index(drop=True)
    return frame


def profile(rows,name):
    if name=='liquid':
        return rows.loc[(rows.minute%1440>=420)&(rows.minute%1440<960)&(rows.spread_ratio<=1.25)]
    if name=='short':
        return rows.loc[rows.pair<=1]
    if name=='slow':
        return rows.loc[rows.pair>=2]
    if name!='full':
        raise ValueError(name)
    return rows


def fit(train,early,mode,method,exit_id,path):
    features=INPUTS+risk.EXTRA+([] if mode==entries.GOLD else entries.RELATIVE)
    key='net_r'+str(exit_id)
    y,v=train[key].to_numpy(),early[key].to_numpy()
    x,vx=matrix(train,features),matrix(early,features)
    freq=train.groupby([train.symbol,train.minute//60]).minute.transform('size').to_numpy()
    decay=240 if method=='robust' else 540
    w=np.exp2((train.minute.to_numpy()-train.minute.max())/(decay*1440))/np.sqrt(freq)
    w/=w.mean()
    leaf=max(40,min(len(train)//80,600))
    params=dict(learning_rate=.06,num_leaves=9,min_data_in_leaf=leaf,lambda_l2=35,max_bin=63,
                seed=1729,num_threads=4,deterministic=True,force_col_wise=True,verbosity=-1,
                objective='regression',metric='l2')
    if method=='native':
        if mode==entries.FOREX:
            params.update(objective='lambdarank',metric='ndcg',ndcg_eval_at=[1],
                          label_gain=list(range(8)),lambdarank_truncation_level=4)
        elif mode==entries.SILVER:
            params.update(objective='multiclass',metric='multi_logloss',num_class=5)
        data=entries.dataset(x,y,train.minute.to_numpy(),w,features,mode)
        valid=entries.dataset(vx,v,early.minute.to_numpy(),None,features,mode,data)
    else:
        if method=='probability':
            params.update(objective='binary',metric='binary_logloss')
            labels,targets=y>0,v>0
        else:
            params.update(objective='huber',alpha=1.25)
            labels,targets=y,v
        data=lgb.Dataset(x,label=labels,weight=w,feature_name=features,categorical_feature=CATEGORIES)
        valid=lgb.Dataset(vx,label=targets,reference=data)
    model=lgb.train(params,data,num_boost_round=90,valid_sets=[valid],
                    callbacks=[lgb.early_stopping(12,verbose=False)])
    model.save_model(str(path))
    prediction=model.predict(vx,num_threads=4)
    # Calibrate non-native scores with only the 90 days preceding selection.
    mapping_mode=mode if method=='native' else entries.FOREX
    transform=entries.mapping(mapping_mode,y,v,prediction)
    return dict(method=method,mode=mapping_mode,transform=transform,exit_id=exit_id,
                rounds=model.current_iteration(),sha256=digest(path),params=params)


def decisions(model,spec,rows):
    # Only the trained exit is considered. Ranking never sees realized outcomes.
    entry=dict(kind=spec['mode'],heads=[spec['transform']])
    best=rank(model,None,rows,stable=True,entry=entry)
    if spec['exit_id']:
        best['manage']=1
        for col in ('net_r','net_bps','held','reason','tie'):
            best[col]=rows.loc[best.index,col+'1']
    best['stress_cost']=rows.loc[best.index,'stress_cost']
    return best


def measure(trades,first):
    priced=trades.loc[trades.reason!=4]
    if priced.empty:
        return dict(passed=False,trades=0,unpriced=len(trades),score=None)
    stats=risk.four_period_check(priced,first)
    n=len(priced)
    missing=len(trades)-n
    pnl=priced.net_r.astype(float)
    curve=np.r_[0.,trades.net_r.where(trades.reason!=4,-1.).astype(float).cumsum()]
    dd=float((np.maximum.accumulate(curve)-curve).max())
    stress=float((pnl-priced.stress_cost).sum())
    score=min(stats['score']*n,stress)-missing-dd
    return dict(passed=bool(stats['stable'] and score>0 and dd<=MAX_DD and missing==0),
                trades=n,unpriced=missing,score=float(score),net_r=float(pnl.sum()),drawdown_r=dd,
                stress_r=stress,blocks=stats['blocks'],counts=stats['counts'])


def evaluate(model,spec,early,validation,day,gold):
    seed=decisions(model,spec,early)
    raw=decisions(model,spec,validation)
    ranked=risk.current_tail(risk.evidence(raw,seed))
    trials=[]
    for q in (.995,.999):
        cutoff=max(0.,float(seed.score.quantile(q)))
        selected=risk.book(ranked,cutoff,stable=True,gold=gold)
        trials.append(dict(cutoff=cutoff,quantile=q,**measure(selected,day)))
    return trials


def quality(result):
    score=result['score']
    return result['passed'],result['trades']>=60,score if score is not None else -np.inf


def search(frame,mode,first,out,update):
    middle=first*1440
    train_end=middle-90*1440
    stop=middle+365*1440
    # Purge outcomes straddling boundaries. Never expose test rows to the search.
    if (frame.minute>=stop).any():
        raise ValueError('Test rows supplied to selection')
    valid=frame[(frame.minute>=middle)&(frame.deadline<=stop)]
    complete=frame.loc[(frame.reason0!=4)&(frame.reason1!=4)]
    train=complete.loc[complete.deadline<=train_end]
    early=complete.loc[(complete.minute>=train_end)&(complete.deadline<=middle)]
    trials=[]
    for i,(session,method,exit_id) in enumerate(PLAN):
        name=f'{session}-{method}-{exit_id}'
        fit_rows,seed,selection=[profile(part,session) for part in (train,early,valid)]
        if min(map(len,(fit_rows,seed,selection)))<100:
            trials.append(dict(name=name,skipped=True))
        else:
            path=out/(name+'.txt')
            spec=fit(fit_rows,seed,mode,method,exit_id,path)
            model=lgb.Booster(model_file=str(path))
            results=evaluate(model,spec,seed,selection,first,mode==entries.GOLD)
            trials.append(dict(name=name,profile=session,spec=spec,results=results,
                               selected=max(results,key=quality)))
        save(out/'trials.json',trials)
        update(i+1,trials[-1])
    candidates=[row for row in trials if 'selected' in row]
    return max(candidates,key=lambda row:quality(row['selected'])) if candidates else None


def final_test(root,index,folder,symbols,frame,winner,test,regimes):
    model_path=folder/(winner['name']+'.txt')
    spec=winner['spec']
    if digest(model_path)!=spec['sha256']:
        raise ValueError('Finalist changed after selection')
    model=lgb.Booster(model_file=str(model_path))
    sample=profile(frame,winner['profile'])
    test_day=(test-EPOCH).days
    warm=sample[(sample.minute>=(test_day-140)*1440)&(sample.deadline<=test_day*1440)]
    raw=decisions(model,spec,sample.loc[sample.minute>=test_day*1440])
    best=risk.current_tail(risk.evidence(raw,decisions(model,spec,warm)))
    mode=entries.kind(symbols)
    cutoff=winner['selected']['cutoff']
    trades=risk.book(best,cutoff,stable=True,gold=mode==entries.GOLD)
    result=measure(trades,test_day)
    result['passed']=result['passed'] and winner['selected']['passed']
    report=replay(root,index,folder,symbols,COSTS,best,cutoff,False,
                  'Protected' if spec['exit_id'] else 'Fixed',True,True,True,
                  dict(entry=dict(kind=mode),regimes=regimes,winner=winner,coverage={}))
    policy=report['policy']
    if policy['trades']!=result['trades'] or (policy['trades'] and not np.isclose(
            policy['stress_total_r'],result['stress_r'],atol=.0001)):
        raise ValueError('Independent stress replay mismatch')
    return result,report


def run(root=ROOT):
    base=root/'search'
    with closing(sqlite3.connect(root/'lease.sqlite3',timeout=0)) as lease:
        lease.execute('BEGIN IMMEDIATE')
        index=read(root/'index.json')
        ft.check_index(index)
        end=date.fromisoformat(index['end'])
        test=end-timedelta(days=364)
        first=(test-EPOCH).days-365
        validation=test-timedelta(days=455)
        status=base/'current.json'
        if status.exists():
            old=read(status)
            if old.get('complete') and old['end']==str(end):
                return old
        job=dict(run=uuid4().hex,started=now(),running=True,complete=False,
                 end=str(end),test=str(test),target_r=2,per_market=len(PLAN),models=[])
        path=base/job['run']
        save(path/'source.json',index)
        def publish():
            job['updated']=now()
            save(path/'summary.json',job)
            save(status,job)
        publish()
        try:
            current=root/'training'/'latest.json'
            source=root/'training'/read(current)['run'] if current.exists() else None
            if source and ft.inventory_id(read(source/'source.json'))!=ft.inventory_id(index):
                source=None
            reports=[]
            for name,symbols in GROUPS.items():
                state=dict(name=name,stage='Preparing',attempts=0,fitted=0,qualified=0)
                job['models'].append(state)
                publish()
                folder=path/name
                folder.mkdir()
                data=source/name if source else None
                manifest=read(data/'dataset.json') if data else {}
                if (manifest.get('costs')!=asdict(COSTS) or manifest.get('sampling')!=SAMPLING
                        or not manifest.get('balanced') or manifest.get('validation')!=str(validation)):
                    data=base/'setups'/name
                    prepare(root,index,symbols,data,validation,COSTS,lambda **k:None,balanced=True)
                frame=load_rows(root,index,data,symbols,validation)
                train=(frame.deadline<=(first-90)*1440)&(frame.reason0!=4)&(frame.reason1!=4)
                regimes=classify(frame,train)
                def update(i,row):
                    state.update(stage='Searching',attempts=i)
                    if 'selected' in row:
                        state['fitted']+=1
                        state['qualified']+=int(row['selected']['passed'])
                    print(name,i,row['name'],row.get('selected',{}).get('score'),flush=True)
                    publish()
                winner=search(frame.loc[frame.minute<(test-EPOCH).days*1440],entries.kind(symbols),first,folder,update)
                if winner is None:
                    state.update(stage='Insufficient history',passed=False)
                    publish()
                    continue
                save(folder/'frozen.json',dict(winner=winner,regimes=regimes,test=str(test)))
                state.update(stage='Testing',candidate=winner['name'],validation=winner['selected'])
                publish()
                result,report=final_test(root,index,folder,symbols,frame,winner,test,regimes)
                state.update(stage='Passed' if result['passed'] else 'Rejected',passed=result['passed'],result=result)
                reports.append(dict(name=name,stage='Complete',**report))
                publish()
                del frame
            export(path,dict(models=reports,test=str(test),end=str(end)))
            job.update(complete=True,passed=all(m['passed'] for m in job['models']))
            return job
        except Exception as exc:
            job['error']=type(exc).__name__
            raise
        finally:
            job['running']=False
            publish()


if __name__=='__main__':
    print(run())
