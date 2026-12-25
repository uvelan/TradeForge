"""Out-of-period historical replication. Refit both policy versions using earlier data only."""
import json
import pandas as pd

from scripts.ai_history import ROOT, save, digest
from scripts.ai_history_check import HISTORY
from scripts.ai_train import train
from scripts.ai_features import check_index


def read(path):
    return json.loads(path.read_bytes())


def summary(job):
    return {row['name']:{key:row['policy'].get(key) for key in (
        'eligible','trades','unpriced','mean_bps','stress','stress_total_r','total_r','drawdown_r','wins','profit_factor','sizing','recovery','sufficient')}
            if 'policy' in row else dict(available=row['available'],eligible=False,sufficient=False,trades=0,
                mean_bps=None,total_r=0,drawdown_r=0,unpriced=0,stress=None)
            for row in job['models']}


def export(directory,job):
    frames=[]
    for row in job['models']:
        if row['stage']=='Insufficient data':
            continue
        p=directory/row['name']
        meta=read(p/'evaluation.json')
        if digest(p/'trades.parquet')!=meta['trades_sha256']:
            raise ValueError('Unexpected ledger digest')
        frame=pd.read_parquet(p/'trades.parquet')
        frame['market']=row['name']
        frame['utc']=pd.to_datetime(frame.minute,unit='m',utc=True)
        frame['side']=frame.buy.map({True:'Buy',False:'Sell'})
        frame['status']=frame.diagnostic_only.map({True:'Diagnostic',False:'Validated simulation'})
        if len(frame) and (str(frame.utc.min().date())<job['test'] or str(frame.utc.max().date())>job['end']):
            raise ValueError('Outside test window')
        for k in ['entry','stop','target','exit','risk']:
            frame[k]=frame.get(k,float('nan'))/100000
        for k in ['slip_bps','fee_bps','stress_bps','stress_r','net_r','net_bps']:
            frame[k]=frame[k].where(frame.priced) if k in frame else float('nan')
        frames.append(frame)
    columns=['market','status','utc','symbol_name','side','pair_name','strategy_name','regime_name',
             'manage_name','entry','stop','target','risk','exit','held','reason_name','tie','priced',
             'net_r','net_bps','slip_bps','fee_bps','stress_bps','stress_r']
    result=pd.concat(frames).sort_values('utc')[columns] if frames else pd.DataFrame(columns=columns)
    result.to_csv(directory/'review.csv',index=False)


def run(root=HISTORY):
    archive=read(root/'index.json')
    check_index(archive,replication=True)
    if archive['end']>=read(ROOT/'index.json')['start']:
        raise ValueError('Overlapping historical samples')
    control=train(root,replication=True,guarded=False,target_r=2)
    if any('policy' not in m for m in control['models']):
        raise RuntimeError('Historical control incomplete')
    source=root/'control'/control['run']
    candidate=train(root,replication=True,target_r=2,prepared=source,version='strategy-v3')
    if any('policy' not in m for m in candidate['models']):
        raise RuntimeError('Historical challenger incomplete')
    compare(root,control,candidate)


def compare(root,control,candidate):
    archive=read(root/'index.json')
    source=root/'control'/control['run']
    folder=root/'training'/candidate['run']
    export(source,control)
    export(folder,candidate)
    result=dict(start=archive['start'],end=archive['end'],test=candidate['test'],validation=candidate['validation'],
                prior_engine=control['engine'],engine=candidate['engine'],
                previous=summary(control),updated=summary(candidate),control_id=control['run'],run=candidate['run'],
                target_r=candidate['target_r'],ticks=sum(x['ticks'] for x in archive['done']),
                bars=sum(x['bars'] for x in archive['done']))
    save(root/'comparison.json',result)
    print(result,flush=True)


if __name__=='__main__':
    run()
