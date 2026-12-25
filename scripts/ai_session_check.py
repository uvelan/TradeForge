"""Post-test sensitivity at the observed metals session boundary. No model changes."""
import numpy as np
import pandas as pd

from scripts.ai_cross_feed import SPRING
from scripts.ai_execution import Costs, charges, levels
from scripts.ai_features import history
from scripts.ai_history import digest, save
from scripts.ai_replication import read

CLOSE=19*60+55


def earlier_close(trades,symbol,time,quotes):
    """Keep the original decisions. Close remaining exposure on the 19:55 UTC opening quote."""
    out=trades.loc[trades.minute%1440<CLOSE].copy()
    out['early_close']=False
    out['exit_minute']=out.minute+out.held-1
    out['net_r']=out.net_r.astype(float)
    for i,row in out.iterrows():
        cutoff=int(row.minute//1440*1440+CLOSE)
        if row.exit_minute<cutoff:
            continue
        at=np.searchsorted(time,cutoff)
        if at>=len(time) or time[at]!=cutoff or at-row.idx!=cutoff-row.minute:
            out.loc[i,'priced']=False
            continue
        direction=1 if row.buy else -1
        mid,entry,risk,_,_,slip,fee=levels(symbol,quotes,int(row.idx),direction,row.distance,Costs())
        price=quotes['bid_open' if row.buy else 'ask_open'][at]-direction*slip
        net=direction*(price-entry)-fee
        worse,commission=charges(symbol,mid,Costs(2,2,3.5))
        out.loc[i,['early_close','exit_minute','entry','exit','risk','net_r','stress_r','priced']]=[
            True,cutoff,float(entry),float(price),float(risk),float(net/risk),
            float((net-2*(worse-slip)-commission+fee)/risk),True]
    out.loc[~out.priced,['net_r','stress_r','exit']]=np.nan
    return out


def check(window=SPRING):
    base=window.base
    result=read(base/'comparison.json')
    for version,key in [('previous','control_id'),('updated','run')]:
        folder=base/'scores'/result[key]
        index=read(folder/'source.json')
        frames=[]
        for name,symbol in [('Gold','XAUUSD'),('Silver','XAGUSD')]:
            path=folder/name/'trades.parquet'
            if digest(path)!=read(folder/name/'evaluation.json')['trades_sha256']:
                raise ValueError('Unexpected decision ledger')
            trades=pd.read_parquet(path)
            out=earlier_close(trades,symbol,*history(base,index,symbol))
            curve=np.r_[0.,out.loc[out.priced,'net_r'].cumsum()]
            summary=dict(trades=int(out.priced.sum()),unpriced=int((~out.priced).sum()),
                         changed=int(out.early_close.sum()),skipped=len(trades)-len(out),
                         total_r=float(curve[-1]),stress_total_r=float(out.stress_r.sum()),
                         drawdown_r=float((np.maximum.accumulate(curve)-curve).max()))
            result[version][name]['early_close']=summary
            print(version,name,summary)
            out['utc']=pd.to_datetime(out.minute,unit='m',utc=True)
            out['exit_utc']=pd.to_datetime(out.exit_minute,unit='m',utc=True).where(out.priced)
            frames.append(out)
        records=pd.concat(frames).sort_values('minute')
        for k in ('entry','exit','risk'):
            records[k]/=100000
        columns=['utc','symbol_name','buy','strategy_name','pair_name','entry','risk','exit_utc','exit',
                 'priced','early_close','net_r','stress_r','diagnostic_only']
        records[columns].to_csv(folder/'metals-1955.csv',index=False)
    save(base/'comparison.json',result)


if __name__=='__main__':
    check()
