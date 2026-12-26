"""Train three independent strategy selectors from one frozen local inventory."""
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from scripts import ai_features as ft
from scripts.ai_history import ROOT, digest, save
from research_backend.app.markets.contracts import FX

GROUPS = {'Gold':('XAUUSD',), 'Silver':('XAGUSD',), 'Forex':FX}
ROUNDS = 150
EPOCH = date(1970,1,1)


def now():
    return datetime.now(UTC).isoformat()


def split_times(end):
    after = date.fromisoformat(end)+timedelta(days=1)
    test = after-timedelta(days=365)
    return test-timedelta(days=183), test


def masks(minutes, validation, test):
    a,b = [(d-EPOCH).days*1440 for d in (validation,test)]
    return (minutes+ft.HORIZON<=a, (minutes>=a)&(minutes+ft.HORIZON<=b), minutes>=b)


def metrics(y, prob, long, short, mid, baseline, threshold):
    active = np.abs(prob-.5)>threshold
    pnl = np.where(prob>=.5,long,short)[active]
    gross = np.where(prob>=.5,mid,-mid)[active]
    p = np.clip(prob,1e-10,1-1e-10)
    return dict(rows=len(y),accuracy=float(np.mean((prob>=.5)==y)),
                baseline=float(np.mean(y==baseline)),
                logloss=float(-np.mean(np.where(y,np.log(p),np.log1p(-p)))),
                trades=len(pnl),wins=int(np.sum(pnl>0)),
                gross_bps=float(gross.mean()) if len(pnl) else None,
                mean_bps=float(pnl.mean()) if len(pnl) else None)


def fit(directory, tables, columns, validation, test, notify):
    from scripts import boosting

    names = list(columns)
    blocks = []
    for instrument,table in enumerate(tables):
        if len(tables)>1:
            table = table.append_column('instrument',pa.array(np.full(table.num_rows,instrument,'int32')))
        blocks.append(table)
    if len(blocks)>1:
        names.append('instrument')
    full = pa.concat_tables(blocks)
    x = np.column_stack([full[k].to_numpy() for k in names])
    y = full['up'].to_numpy()
    times = full['entry_minute'].to_numpy()
    train,val,hold = masks(times,validation,test)
    if min(train.sum(),val.sum(),hold.sum())<1000 or len(np.unique(y[train]))<2:
        raise ValueError('Insufficient samples for a chronological split')
    counts = dict(train=int(train.sum()),validation=int(val.sum()),test=int(hold.sum()))
    notify(stage='Fitting',splits=counts,features=len(names),percent=57)
    options = dict(feature_name=names,categorical_feature=['instrument'] if len(tables)>1 else [])
    training = boosting.Dataset(x[train],label=y[train],**options)
    scoring = boosting.Dataset(x[val],label=y[val],reference=training)
    params = dict(objective='binary',metric='binary_logloss',learning_rate=.05,num_leaves=15,
                  min_data_in_leaf=350,lambda_l2=10,max_bin=127,num_threads=4,seed=1729)
    def report(epoch, loss):
        if epoch%5==0:
            notify(iteration=epoch+1,percent=58+int(34*(epoch+1)/ROUNDS),
                   validation_loss=float(loss))
    model = boosting.train(params,training,scoring,ROUNDS,report=report)
    notify(stage='Scoring holdout',iteration=model.current_iteration(),percent=94)
    valid_prob = model.predict(x[val],num_threads=4)
    cutoff = float(np.quantile(np.abs(valid_prob-.5),.9))
    baseline = int(y[train].mean()>=.5)
    path = directory/'model.ubj'
    model_sha = model.save_model(path)
    prob = model.predict(x[hold],num_threads=4)
    restored = boosting.load(path, model_sha)
    if not np.allclose(prob,restored.predict(x[hold],num_threads=4),atol=1e-12,rtol=0):
        raise ValueError('Saved predictions differ from trained model')
    def score(mask,p):
        return metrics(y[mask],p,full['long_bps'].to_numpy()[mask],full['short_bps'].to_numpy()[mask],
                       full['mid_bps'].to_numpy()[mask],baseline,cutoff)
    valid_result = score(val,valid_prob)
    result = score(hold,prob)
    trades = np.abs(prob-.5)>cutoff
    pnl = np.where(prob>=.5,full['long_bps'].to_numpy()[hold],full['short_bps'].to_numpy()[hold])
    pred = full.select(['entry_minute','up','long_bps','short_bps','mid_bps']+(['instrument'] if len(tables)>1 else [])).filter(hold)
    for name,values in [('probability_up',prob),('selected',trades),('return_bps',np.where(trades,pnl,0))]:
        pred = pred.append_column(name,pa.array(values))
    prediction_path = directory/'holdout.parquet'
    pq.write_table(pred,prediction_path,compression='zstd')
    importance = model.booster.get_score(importance_type='total_gain')
    gains = np.array([importance.get(name, 0.) for name in names])
    leaders = [names[i] for i in np.argsort(-gains)[:5] if gains[i]>0]
    month = times[hold].astype('datetime64[m]').astype('datetime64[M]')
    monthly = []
    for key in np.unique(month):
        marked = (month==key)&trades
        monthly.append(dict(month=str(key),trades=int(marked.sum()),
                            mean_bps=float(pnl[marked].mean()) if marked.any() else None))
    details = dict(model_sha256=model_sha,predictions_sha256=digest(prediction_path),
                   model_format=boosting.FORMAT,xgboost=boosting.VERSION,parameters=params,columns=names,
                   majority_class=baseline,threshold=.5+cutoff,rounds=model.current_iteration(),
                   validation=valid_result,holdout=result,top=leaders,monthly=monthly)
    save(directory/'evaluation.json',details)
    return dict(result=result,threshold=.5+cutoff,validation_loss=valid_result['logloss'],top=leaders,monthly=monthly)


def train_group(root, index, directory, symbols, validation, test, notify):
    directory.mkdir(parents=True)
    tables = []
    excluded = 0
    sources = {}
    for n,symbol in enumerate(symbols):
        notify(stage='Verifying '+symbol, percent=int(55*n/len(symbols)))
        time,data = ft.history(root,index,symbol)
        notify(stage='Building '+symbol,percent=int(55*(n+.35)/len(symbols)))
        table,columns,missing = ft.dataset(time,data)
        del time,data
        path = directory/(symbol+'.parquet')
        pq.write_table(table,path,compression='zstd')
        sources[symbol] = dict(rows=table.num_rows,excluded=missing,sha256=digest(path))
        tables.append(table)
        excluded += missing
        notify(rows=sum(t.num_rows for t in tables),excluded=excluded,percent=int(55*(n+1)/len(symbols)))
    save(directory/'dataset.json',dict(symbols=list(symbols),inputs=columns,files=sources))
    return fit(directory,tables,columns,validation,test,notify)


def train(root=ROOT, *, target_r=None, prepared=None, replication=False, guarded=True,
          version=None,period=None):
    from scripts import boosting
    from scripts.ai_execution import Costs
    from scripts.ai_selector import fit_policy, InsufficientSplit
    if replication and root.resolve()==ROOT.resolve():
        raise ValueError('Use a separate archive for replication')
    if not guarded and not replication:
        raise ValueError('The previous selector is for replication only')
    version=version or ('strategy-v6' if guarded else 'strategy-v2')
    if version not in ('strategy-v2','strategy-v3','strategy-v4','strategy-v5','strategy-v6') or (version=='strategy-v2')==guarded:
        raise ValueError('Incompatible policy generation')
    if not replication and (period or version!='strategy-v6'):
        raise ValueError('Use isolated data for comparison')
    control=not guarded or (version=='strategy-v3' and period is not None)
    base = root/('control' if control else 'training')
    base.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(root/'lease.sqlite3',timeout=0)) as lease:
        lease.execute('BEGIN IMMEDIATE')
        index = json.loads((root/'index.json').read_bytes())
        ft.check_index(index,replication=replication)
        settings = base/'settings.json'
        if target_r is None:
            target_r = json.loads(settings.read_bytes())['target_r'] if settings.exists() else 2.
        costs = Costs(target_r=target_r)
        if prepared and ft.inventory_id(json.loads((prepared/'source.json').read_bytes()))!=ft.inventory_id(index):
            raise ValueError('The archive changed since preparation')
        save(settings,dict(target_r=target_r))
        validation,test = period or split_times(index['end'])
        balanced=version in ('strategy-v5','strategy-v6')
        if balanced and not period:
            validation=test-timedelta(days=455)
        if not (date.fromisoformat(index['start'])<validation<test<=date.fromisoformat(index['end'])
                and (test-validation).days==(455 if balanced else 183)):
            raise ValueError('Invalid chronological test')
        run = uuid4().hex
        folder = base/run
        save(folder/'source.json',index)
        state = dict(run=run,running=True,started=now(),start=index['start'],end=index['end'],
                     engine=version,model_format=boosting.FORMAT,xgboost=boosting.VERSION,target_r=target_r,
                     validation=str(validation),test=str(test),rounds=ROUNDS,
                     models=[dict(name=k,symbols=list(v),stage='Waiting',percent=0,rows=0,excluded=0)
                             for k,v in GROUPS.items()])

        def publish():
            state['updated'] = now()
            save(folder/'run.json',state)
            save(base/'current.json',state)

        publish()
        try:
            for row in state['models']:
                def notify(**values):
                    row.update(values)
                    publish()
                try:
                    info = fit_policy(root,index,folder/row['name'],row['symbols'],validation,test,notify,
                                      costs,prepared/row['name'] if prepared else None,guarded=guarded,
                                      stable=version=='strategy-v4' or balanced,balanced=balanced,
                                      specialized=version=='strategy-v6')
                    notify(stage='Complete',percent=100,**info)
                    print(row['name'],info['policy']['trades'],info['policy']['mean_bps'],flush=True)
                except InsufficientSplit as exc:
                    notify(stage='Insufficient data' if replication else 'Failed',error=str(exc),
                           available=exc.counts)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    notify(stage='Failed',error=str(exc)[:180] if isinstance(exc,ValueError) else type(exc).__name__)
        finally:
            state['running'] = False
            publish()
        if all(r['stage']=='Complete' or (replication and r['stage']=='Insufficient data')
               for r in state['models']):
            save(base/'latest.json',state)
        return state


if __name__=='__main__':
    result = train()
    raise SystemExit(int(any(r['stage']!='Complete' for r in result['models'])))
