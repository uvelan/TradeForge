"""Fit an expected net-R policy. Rank simultaneous strategy, horizon and exit alternatives."""
from dataclasses import asdict
import json
from shutil import copyfile

import numpy as np
import pandas as pd

from scripts import ai_features as ft
from scripts import ai_risk, ai_entries
from scripts.ai_execution import REASONS, charges, Costs
from scripts.ai_history import digest, save
from scripts.ai_opportunities import INPUTS, CATEGORIES, EXITS, FAMILIES, outcomes
from scripts.ai_policy_data import prepare, SAMPLING
from scripts.ai_train import EPOCH, ROUNDS

PAIRS = [ft.FRAMES[a].upper()+'/'+ft.FRAMES[b].upper() for a,b in ft.PAIRS]
REGIMES = ['Quiet range','Active range','Quiet trend','Active trend']


class InsufficientSplit(ValueError):
    def __init__(self,train,early,calibration,test):
        self.counts=dict(train=int(train),early=int(early),calibration=int(calibration),test=int(test))
        super().__init__('Insufficient policy split')


def classify(df,train):
    # Identify typical speed and directional efficiency jointly using training rows only.
    x = np.column_stack([np.log(df.speed.clip(.1,10)),df.efficiency]).astype('float64')
    sample = x[train]
    if len(sample)>100000:
        sample = sample[np.random.default_rng(105).choice(len(sample),100000,replace=False)]
    mu,std = sample.mean(axis=0),np.maximum(sample.std(axis=0),1e-6)
    z = (sample-mu)/std
    centers = np.array([[-1,-1],[1,-1],[-1,1],[1,1]],float)
    def nearest(a):
        return (np.sum(centers**2,axis=1)-2*(a@centers.T)).argmin(axis=1)
    for _ in range(20):
        label=nearest(z)
        for j in range(4):
            if np.any(label==j):
                centers[j]=z[label==j].mean(axis=0)
    order = centers[:,1].argsort().reshape(2,2)
    centers = centers[np.concatenate([g[centers[g,0].argsort()] for g in order])]
    df['regime']=nearest((x-mu)/std)
    return dict(mean=mu.tolist(),scale=std.tolist(),centers=centers.tolist(),names=REGIMES)


def matrix(frame,inputs=INPUTS):
    x = np.empty((len(frame),len(inputs)),dtype='float32')
    for i,key in enumerate(inputs):
        x[:,i]=frame[key]
    return x


def examples(frame,inputs=INPUTS):
    fixed,protected = frame.net_r0.to_numpy(),frame.net_r1.to_numpy()
    return matrix(frame,inputs),(fixed+protected)/2,protected-fixed


def predictions(model,exits,frame,*,stable=False,entry=None):
    """Score decision features without any realized outcomes."""
    x=matrix(frame,model.feature_name())
    center=model.predict(x,num_threads=4)
    if stable:
        friction=ai_risk.friction(frame)
        if entry:
            # These heads already estimate outcomes after execution costs.
            fixed=ai_entries.payoff(center,entry['kind'],entry['heads'][0])
            protected=(ai_entries.payoff(exits.predict(x,num_threads=4),entry['kind'],entry['heads'][1])
                       if exits is not None else fixed)
        else:
            fixed=center-friction
            protected=exits.predict(x,num_threads=4)-friction if exits is not None else fixed
    else:
        difference=exits.predict(x,num_threads=4) if exits is not None else np.zeros(len(x))
        fixed,protected=center-difference/2,center+difference/2
    best = frame[['minute','symbol','idx','buy','strategy','pair','distance','regime']].copy()
    best['manage'] = (protected>fixed).astype(int)
    best['score'] = np.maximum(protected,fixed)
    if stable:
        # Discount the winner's advantage when two independently fitted heads disagree.
        best['score']-=.25*np.abs(protected-fixed)
        best['extra_slip_r']=friction-frame.spread_r.to_numpy()/(1+.5*(frame.cost_r-frame.spread_r).to_numpy())
    return best


def rank(model,exits,frame,*,stable=False,entry=None):
    best=predictions(model,exits,frame,stable=stable,entry=entry)
    for key in ('net_r','net_bps','held','reason','tie'):
        best[key] = np.where(best.manage,frame[key+'1'],frame[key+'0'])
    return best.sort_values(['minute','symbol','score'],ascending=[True,True,False],
                            kind='stable').drop_duplicates(['minute','symbol'])


def select(best,cutoff):
    # A position occupies its instrument until the recorded exit, plus a five-minute cooldown.
    candidates=best[best.score>=cutoff]
    free,chosen={},[]
    for idx,sym,minute,held in candidates[['symbol','minute','held']].itertuples():
        if minute>=free.get(sym,0):
            chosen.append(idx)
            free[sym]=minute+held+5
    return candidates.loc[chosen].copy()


def calibrate(best,guarded=False,*,first_day=None,reference=None,mode=None):
    # No tuning on the final test year. Penalize a threshold supported by few independent dates.
    trials=[]
    basis=best if reference is None else reference
    for quantile in (.95,.99,.995,.999):
        cutoff=max(0.,float(basis.score.quantile(quantile)))
        taken=ai_risk.book(best,cutoff,stable=first_day is not None,gold=mode==ai_entries.GOLD) if guarded else select(best,cutoff)
        if taken.empty:
            continue
        # A quote after a gap is not an executable exit. Match the stability checks.
        net=taken.net_r if first_day is None else taken.net_r.where(taken.reason!=4,-1.)
        daily=net.groupby(taken.minute//1440).sum()
        mean=float(net.mean())
        support=len(taken)>=25 and len(daily)>=12
        score=ai_risk.confidence(taken) if guarded else mean-float(daily.std(ddof=0)*np.sqrt(len(daily))/len(taken))
        trial=dict(cutoff=cutoff,trades=len(taken),dates=len(daily),mean_r=mean,
                   supported=support,score=score)
        if first_day is not None:
            check=ai_risk.consistency if reference is None else ai_risk.four_period_check
            trial.update(check(taken,first_day))
            trial['supported']=support and trial['stable']
            if mode==ai_entries.GOLD:
                curve=np.r_[0.,net.cumsum()]
                dd=float((np.maximum.accumulate(curve)-curve).max())
                trial['drawdown_r']=dd
                trial['score']-=dd/len(taken)
        trials.append(trial)
    valid=[r for r in trials if r['supported'] and r['score']>0]
    if valid:
        return max(valid,key=lambda r:r['score'])['cutoff'],True,trials
    # Keep a diagnostic paper cohort visible even when validation prefers cash.
    if mode:
        return max(0.,float(basis.score.quantile(.999))),False,trials
    return float(basis.score.quantile(.995)),False,trials


def summarize(trades):
    n=len(trades)
    r=trades.net_r.to_numpy(dtype=float)
    realized=trades.net_r.groupby(trades.minute+trades.held).sum()
    curve=np.r_[0,np.cumsum(realized.to_numpy(dtype=float))]
    losses=-r[r<0].sum()
    return dict(trades=n,wins=int((r>0).sum()),mean_bps=float(trades.net_bps.mean()) if n else None,
                total_r=float(r.sum()),mean_r=float(r.mean()) if n else None,
                drawdown_r=float(np.max(np.maximum.accumulate(curve)-curve)),
                profit_factor=float(r[r>0].sum()/losses) if losses>0 else None,
                ambiguous=int(trades.tie.sum()),gaps=int((trades.reason==4).sum()))


def breakdown(trades,key,labels):
    return [dict(label=label,**summarize(trades[trades[key]==i])) for i,label in enumerate(labels)]


def ledger(root,index,symbols,trades,costs):
    # Independently replay the selected rows and keep executable levels and stress attribution.
    for number,symbol in enumerate(symbols):
        selected=trades[trades.symbol==number]
        if selected.empty:
            continue
        time,data=ft.history(root,index,symbol)
        for (pair,mode),part in selected.groupby(['pair','manage']):
            width=ft.PAIRS[pair][1]
            result=outcomes(symbol,time,data,part,width,costs,mode)
            if not np.allclose(part.net_r,result['net_r'],atol=1e-6):
                raise ValueError('Selected trade replay mismatch')
            for key in ('entry','stop','target','exit','risk','slip_bps','fee_bps'):
                trades.loc[part.index,key]=result[key]
            mid=(data['bid_open'][part.idx]+data['ask_open'][part.idx])/2
            slip,fee=charges(symbol,mid,Costs(costs.target_r,2*costs.slippage_ticks,3.5))
            # Same observed fills and exit decisions, with extra round-trip friction.
            stress=part.net_bps+result['slip_bps']+result['fee_bps']-10000*(2*slip+fee)/mid
            trades.loc[part.index,'stress_bps']=stress
            trades.loc[part.index,'stress_r']=stress*mid/(10000*result['risk'])
        del time,data
    return float(trades.stress_bps.mean()) if len(trades) else None


def fit_policy(root,index,directory,symbols,validation,test,notify,costs,prepared=None,*,guarded=True,stable=False,balanced=False,specialized=False):
    from scripts import boosting
    if prepared is None:
        prepare(root,index,symbols,directory,validation,costs,notify,balanced=balanced)
    else:
        directory.mkdir(parents=True)
        manifest=json.loads((prepared/'dataset.json').read_bytes())
        if manifest.get('sampling')!=SAMPLING:
            raise ValueError('Regenerate examples with training-only sampling')
        if manifest.get('balanced',False)!=balanced or manifest.get('validation',str(validation))!=str(validation):
            raise ValueError('Mismatched stop policy or sampling boundary')
        if manifest['symbols']!=list(symbols) or manifest['costs']!=asdict(costs):
            raise ValueError('Wrong dataset settings')
        for name in symbols:
            src=prepared/(name+'.parquet')
            if digest(src)!=manifest['files'][name]['sha256']:
                raise ValueError('Invalid strategy dataset')
            copyfile(src,directory/src.name)
        save(directory/'dataset.json',manifest)
    inputs=INPUTS+ai_risk.EXTRA if guarded else INPUTS
    if guarded:
        notify(stage='Checking cost and trend context',percent=51)
        rows=pd.concat([ai_risk.enrich(root,index,directory/(name+'.parquet'),name)
                        for name in symbols],ignore_index=True)
        rows=rows.loc[ai_risk.admissible(rows)].reset_index(drop=True)
    else:
        rows=pd.concat([pd.read_parquet(directory/(name+'.parquet')) for name in symbols],ignore_index=True)
    mode=ai_entries.kind(symbols) if specialized else None
    if mode in (ai_entries.SILVER,ai_entries.FOREX):
        notify(stage='Aligning cross-market returns',percent=52)
        ai_entries.relative(rows,root,index,symbols)
        inputs=inputs+ai_entries.RELATIVE
        rows=rows.dropna(subset=ai_entries.RELATIVE).reset_index(drop=True)
    a,b=[(v-EPOCH).days*1440 for v in (validation,test)]
    middle=a+(90 if balanced else 91)*1440
    # Missing next quotes cannot supply an intraday fill or cross the training boundary.
    gaps=(rows.reason0==4)|(rows.reason1==4)
    train=(rows.deadline<=a)&~gaps
    early=(rows.minute>=a)&(rows.deadline<=middle)&~gaps
    calibration=(rows.minute>=middle)&(rows.deadline<=b)&(~gaps|stable)
    test_mask=rows.minute>=b
    counts=dict(train=int(train.sum()),validation=int(early.sum()+calibration.sum()),test=int(test_mask.sum()))
    if min(train.sum(),early.sum())<100 or min(calibration.sum(),test_mask.sum())==0:
        raise InsufficientSplit(train.sum(),early.sum(),calibration.sum(),test_mask.sum())
    notify(stage='Learning regimes',rows=sum(counts.values()),excluded=int(gaps.sum()),features=len(inputs),
           splits=counts,percent=52)
    regimes=classify(rows,train)
    coverage={FAMILIES[i]:int((rows.strategy[train]==i).sum()) for i in range(len(FAMILIES))}
    x,y,delta=examples(rows[train],inputs)
    vx,vy,vdelta=examples(rows[early],inputs)
    # Avoid giving a burst of near-duplicate setups the weight of independent observations.
    weights=None
    if guarded:
        fit=rows.loc[train,['minute','symbol']]
        freq=fit.groupby([fit.symbol,fit.minute//60]).minute.transform('size').to_numpy()
        weights=1/np.sqrt(freq)
        weights/=weights.mean()
    if stable:
        # Fit each payoff separately. Strip known friction from the labels, then
        # subtract the actual observable cost once at ranking time.
        weights*=np.exp2((fit.minute.to_numpy()-a)/(540*1440))
        if balanced:
            # Downweight simultaneous strategy labels on the same underlying move.
            weights/=np.sqrt(fit.groupby(['symbol','minute']).minute.transform('size').to_numpy())
        weights/=weights.mean()
    params=dict(objective='regression',metric='l2',learning_rate=.05,num_leaves=15,min_data_in_leaf=500,
                lambda_l2=30,max_bin=63,seed=1729,num_threads=4)
    if stable:
        params.update(num_leaves=10,lambda_l2=60)
    entry=None
    if specialized:
        (model,exits),entry,params,loss=ai_entries.fit(
            mode,params,inputs,x,vx,rows.loc[train,['minute','net_r0','net_r1']],
            rows.loc[early,['minute','net_r0','net_r1']],weights,ROUNDS,notify)
    else:
        if stable:
            y=y+ai_risk.friction(rows[train])-delta/2
            vy=vy+ai_risk.friction(rows[early])-vdelta/2
            delta,vdelta=y+delta,vy+vdelta
            dataset=boosting.Dataset(x,label=y,weight=weights,feature_name=inputs,categorical_feature=CATEGORIES)
            tune=boosting.Dataset(vx,label=vy,reference=dataset)
        else:
            dataset=boosting.Dataset(np.vstack([x,x]),label=np.r_[y-delta/2,y+delta/2],
                                weight=None if weights is None else np.tile(weights,2),
                                feature_name=inputs,categorical_feature=CATEGORIES)
            tune=boosting.Dataset(np.vstack([vx,vx]),label=np.r_[vy-vdelta/2,vy+vdelta/2],reference=dataset)
        def progress(epoch, metric):
            if epoch%10==0:
                notify(stage='Fitting net R',iteration=epoch+1,percent=55+int(30*epoch/ROUNDS),
                       validation_loss=float(metric))
        model=boosting.train(params,dataset,tune,ROUNDS,report=progress)
        notify(stage='Learning protected exits' if stable else 'Learning exit advantage',percent=82)
        exit_train=boosting.Dataset(x,label=delta,weight=weights,feature_name=inputs,categorical_feature=CATEGORIES)
        exit_val=boosting.Dataset(vx,label=vdelta,reference=exit_train)
        exits=boosting.train(params,exit_train,exit_val,ROUNDS)
        loss=float(np.mean((model.predict(vx,num_threads=4)-vy)**2))
    scope=','.join(symbols)
    path=directory/'model.ubj'
    model_sha=model.save_model(path,scope=scope)
    exit_path=directory/'exit.ubj'
    exit_sha=exits.save_model(exit_path,scope=scope)
    restored=[]
    for original,file,checksum in ((model,path,model_sha),(exits,exit_path,exit_sha)):
        head=boosting.load(file,checksum,scope=scope)
        if not np.array_equal(original.predict(vx,num_threads=4),head.predict(vx,num_threads=4)):
            raise ValueError('Saved model does not reproduce validation predictions')
        restored.append(head)
    model,exits=restored
    notify(stage='Calibrating entries',percent=86,iteration=model.current_iteration())
    # Freeze the choice of fixed vs conditional management before reading test predictions.
    candidates={}
    warm={}
    for name,head in [('Fixed',None),('Adaptive',exits)]:
        warm[name]=rank(model,head,rows[calibration],stable=stable,entry=entry)
        seed=rank(model,head,rows[early],stable=True,entry=entry) if balanced else None
        if balanced:
            choices=ai_risk.current_tail(ai_risk.evidence(warm[name],seed))
        else:
            choices=ai_risk.recent_penalty(warm[name]) if guarded else warm[name]
        reference=ai_risk.evidence(seed) if balanced else None
        cutoff,passed,trials=calibrate(choices,guarded,first_day=middle//1440 if stable else None,
                                       reference=reference,mode=mode)
        score=max((v['score'] for v in trials if v['supported']),default=None)
        candidates[name]=dict(cutoff=cutoff,eligible=passed,trials=trials,score=score)
    # A short study can still report diagnostic outcomes without authorizing a sparse fit.
    sufficient=int((calibration&~gaps).sum())>=100
    approved=[k for k,v in candidates.items() if v['eligible'] and sufficient]
    chosen=max(approved,key=lambda k:candidates[k]['score']) if approved else 'Adaptive'
    cutoff=candidates[chosen]['cutoff']
    eligible=bool(approved)
    notify(stage='Replaying test year',percent=91)
    best=rank(model,exits if chosen=='Adaptive' else None,rows[test_mask],stable=stable,entry=entry)
    if balanced:
        best=ai_risk.current_tail(ai_risk.evidence(best,warm[chosen]))
    elif guarded:
        best=ai_risk.recent_penalty(best,warm[chosen])
    return replay(root,index,directory,symbols,costs,best,cutoff,eligible,chosen,sufficient,stable,guarded,
                  dict(params=params,model_format=boosting.FORMAT,xgboost=boosting.VERSION,model_sha256=model_sha,
                       exit_sha256=exit_sha,exit_iterations=exits.current_iteration(),
                       inputs=inputs,regimes=regimes,calibration=candidates,coverage=coverage,
                       balanced=balanced,entry=entry,validation_loss=loss))


def replay(root,index,directory,symbols,costs,best,cutoff,eligible,chosen,sufficient,stable,guarded,metadata):
    entry=metadata.get('entry')
    gold=bool(entry and entry['kind']==ai_entries.GOLD)
    trades=ai_risk.book(best,cutoff,stable=stable,gold=gold) if guarded else select(best,cutoff)
    total=len(trades)
    # Preserve gaps in the decision ledger, never claim a fill through an unknown interval.
    trades['priced']=trades.reason!=4
    trades['diagnostic_only']=not eligible
    priced=trades[trades.priced].copy()
    stress=ledger(root,index,symbols,priced,costs)
    for key in ('entry','stop','target','exit','risk','slip_bps','fee_bps','stress_bps','stress_r'):
        if key in priced:
            trades[key]=priced[key]
    for key,names in [('symbol',symbols),('pair',PAIRS),('strategy',FAMILIES),('regime',REGIMES),
                      ('manage',EXITS),('reason',REASONS)]:
        trades[key+'_name']=trades[key].map(dict(enumerate(names)))
    trades.to_parquet(directory/'trades.parquet',index=False)
    months=priced.minute.to_numpy().astype('datetime64[m]').astype('datetime64[M]')
    monthly=[dict(month=str(m),**summarize(priced[months==m])) for m in np.unique(months)]
    result=dict(**summarize(priced),stress=stress,unpriced=total-len(priced),candidates=len(best),
                stress_total_r=float(priced.stress_r.sum()) if len(priced) else None,
                recovery=ai_risk.recovery_test(priced) if stable else None,
                sizing=ai_risk.sizing(priced) if guarded else None,
                eligible=eligible,cutoff=cutoff,management=chosen,sufficient=sufficient,
                strategy=breakdown(priced,'strategy',FAMILIES),timeframes=breakdown(priced,'pair',PAIRS),
                regimes=breakdown(priced,'regime',REGIMES),exits=breakdown(priced,'reason',REASONS),
                plans=breakdown(priced,'manage',EXITS),instruments=breakdown(priced,'symbol',symbols))
    save(directory/'evaluation.json',dict(metadata,
         trades_sha256=digest(directory/'trades.parquet'),
         limits=ai_risk.GOLD_LIMITS if gold else ai_risk.STABLE_LIMITS if stable else ai_risk.LIMITS if guarded else None,
         prediction_basis=entry['kind'] if entry else 'fixed_and_protected_before_known_friction' if stable else 'pooled_and_delta',
         holdout=result,monthly=monthly))
    return dict(entry_model=entry['kind'] if entry else None,policy=result,monthly=monthly,coverage=metadata['coverage'],validation_loss=metadata.get('validation_loss'))
