"""Causal context and portfolio-level admission for the research selectors."""
import numpy as np
import pandas as pd

from scripts.ai_features import history

EXTRA=['trend15','trend60','trend240','eff60','vol_ratio','spread_ratio',
       'coherence','coverage60','cost_speed','dislocation']
LIMITS=dict(daily_entries=3,daily_loss_r=2,weekly_loss_r=4,loss_pause=60,win_pause=15,
            max_cost_r=.15,minimum_coverage=.95,minimum_remaining=.5)
STABLE_LIMITS=dict(LIMITS,daily_entries=2,weekly_loss_r=3,loss_pause=90,win_pause=30)
GOLD_LIMITS=dict(STABLE_LIMITS,daily_entries=1,weekly_loss_r=2)


def context(frame,time,data):
    # Decision quote is available at entry. No entry-minute extremes or closes.
    idx=frame.idx.to_numpy()
    at=frame.minute.to_numpy()
    if np.any(time[idx]!=at) or np.any(idx==0):
        raise ValueError('Feature clock differs from frozen quote data')
    mid=(data['bid_close']+data['ask_close'])/2
    spread=data['ask_close']-data['bid_close']
    moves=np.r_[0,np.diff(mid)]
    path=np.r_[0,np.cumsum(np.abs(moves))]
    sq=np.r_[0,np.cumsum(moves*moves)]
    widths=np.r_[0,np.cumsum(spread,dtype=float)]
    sign=np.where(frame.buy,1,-1)
    out={}
    for minutes in (15,60,240):
        start=np.maximum(1,np.searchsorted(time,at-minutes))
        n=np.maximum(1,idx-start)
        change=mid[idx-1]-mid[start-1]
        total=np.maximum(1,sq[idx]-sq[start])
        out['trend'+str(minutes)]=sign*change/np.sqrt(total)
        if minutes==60:
            out['coverage60']=n/60
            out['eff60']=np.abs(change)/np.maximum(1,path[idx]-path[start])
            out['spread_ratio']=(data['ask_open'][idx]-data['bid_open'][idx])/np.maximum(1,(widths[idx]-widths[start])/n)
            recent=total/n
        if minutes==240:
            out['vol_ratio']=np.sqrt(recent/(total/n))
    out['coherence']=sum(np.sign(out['trend'+str(w)]) for w in (15,60,240))
    out['dislocation']=np.abs(out['trend15']-out['trend240'])
    out['cost_speed']=frame.cost_r.to_numpy()/np.maximum(.1,frame.speed.to_numpy())
    for k,v in out.items():
        frame[k]=v.astype('float32')
    return frame


def enrich(root,index,path,symbol):
    df=pd.read_parquet(path)
    return context(df,*history(root,index,symbol))


def admissible(frame):
    # Exclude high execution costs, stale markets and truncated exit horizons.
    return (frame.cost_r<=LIMITS['max_cost_r'])&(frame.spread_ratio<=1.75)&(
        frame.coverage60>=LIMITS['minimum_coverage'])&(frame.remaining>=LIMITS['minimum_remaining'])


def recent_penalty(best,prior=None):
    """Discount overoptimistic strategy/timeframe predictions using completed UTC days.

    Every setup has expired by the daily cutoff. A burst of similar signals has
    one vote per day. A cold-start group gets no penalty and no bonus.
    """
    columns=['minute','pair','strategy','net_r','reason','score']
    records=best[columns] if prior is None else pd.concat([prior[columns],best[columns]])
    records=records[records.reason!=4].copy()
    records['day']=pd.to_datetime(records.minute//1440,unit='D')
    records['error']=records.net_r-records.score
    daily=records.groupby(['pair','strategy','day']).error.mean().unstack(['pair','strategy'])
    dates=pd.to_datetime(best.minute//1440,unit='D')
    daily=daily.reindex(daily.index.union(pd.DatetimeIndex(dates.unique())).sort_values())
    past=daily.rolling('42D',closed='left',min_periods=1)
    residual=(past.sum()/(past.count()+20)).fillna(0).clip(lower=-.05,upper=0)
    if residual.empty:
        return best
    values=residual.stack(['pair','strategy'])
    keys=pd.MultiIndex.from_arrays([dates,best.pair,best.strategy])
    out=best.copy()
    out['base_score']=out.score
    out['score']+=values.reindex(keys,fill_value=0).to_numpy()
    return out


def evidence(best,prior=None):
    """Shrink each score toward the recent realized edge of its setup, one vote per day.

    No current-day observation or future quote affects the adjustment. The score
    floor tracks the median of earlier daily tails to avoid stale cutoffs.
    """
    cols=['minute','pair','strategy','net_r','reason','score']
    history=(best[cols] if prior is None else pd.concat([prior[cols],best[cols]])).reset_index(drop=True)
    dates=pd.to_datetime(history.minute//1440,unit='D')
    days=pd.DatetimeIndex(dates.unique()).sort_values()
    errors=(history.net_r-history.score).where(history.reason!=4)
    evidence=errors.groupby([dates,history.pair,history.strategy]).mean()
    daily=evidence.unstack(['pair','strategy']).reindex(days)
    past=daily.rolling('90D',closed='left',min_periods=1)
    adjustment=(past.sum()/(past.count()+40)).fillna(0).clip(-.10,.10)
    keys=pd.MultiIndex.from_arrays([dates,history.pair,history.strategy])
    change=adjustment.stack(['pair','strategy']).reindex(keys,fill_value=0).to_numpy()
    corrected=history.score+change
    tail=corrected.groupby(dates).quantile(.995)
    floor=tail.rolling('42D',closed='left',min_periods=10).median()
    result=best.copy()
    result['base_score']=best.score
    result['score']=corrected.iloc[len(history)-len(best):].to_numpy()
    result['floor']=floor.reindex(dates.iloc[len(history)-len(best):]).to_numpy()
    return result


def current_tail(ranked):
    return ranked.loc[ranked.floor.isna()|(ranked.score>ranked.floor)]


def book(best,cutoff,*,stable=False,gold=False):
    """One position per market model. Use an exit only once its minute is over."""
    pool=best[best.score>=cutoff].sort_values(['minute','score','symbol'],ascending=[True,False,True])
    bounds=GOLD_LIMITS if gold else STABLE_LIMITS if stable else LIMITS
    free=0
    day=week=None
    keep=[]
    for idx,at,held,net,reason in pool[['minute','held','net_r','reason']].itertuples():
        if at<free:
            continue
        current=at//1440
        if current!=day:
            day=current
            day_r=0.
            entries=0
        if (day+3)//7!=week:
            week=(day+3)//7
            week_r=0.
        if entries>=bounds['daily_entries'] or day_r<=-bounds['daily_loss_r'] or week_r<=-bounds['weekly_loss_r']:
            continue
        keep.append(idx)
        entries+=1
        # Unknown exit prices cannot release the market for another order today.
        if reason==4:
            free=(day+1)*1440
            continue
        free=at+held+(bounds['loss_pause'] if net<0 else bounds['win_pause'])
        day_r+=net
        week_r+=net
    return pool.loc[keep].copy()


def friction(frame):
    """Convert the known entry spread and two assumed slips to planned R.

    Standard commission is zero. cost_r is per stop distance. Planned risk
    includes one exit slip in addition to that distance.
    """
    return (frame.cost_r/(1+.5*(frame.cost_r-frame.spread_r))).to_numpy(dtype=float)


def consistency(sample,first_day):
    """Require distributed evidence over three fixed parts of the 92-day calibration block."""
    block=((sample.minute//1440-first_day)*3//92).clip(0,2)
    # A missing quote cannot count as a successful validation outcome.
    priced=sample.copy()
    priced.loc[priced.reason==4,'net_r']=-1.
    by_block=priced.groupby(block).net_r.agg(['sum','count']).reindex([0,1,2],fill_value=0)
    # Extra slippage check, in R, at the same entry/exit decisions.
    stress=float((priced.net_r-priced.extra_slip_r).mean())
    stable=bool((by_block['count']>=4).all() and (by_block['sum']>0).sum()>=2)
    return dict(stable=stable,blocks=by_block['sum'].tolist(),stress_r=stress,
                score=min(stress,confidence(priced)))


def four_period_check(sample,first_day):
    """Evaluate a locked cutoff across a full year after early stopping."""
    blocks=(sample.minute//1440-first_day)*4//365
    if not blocks.between(0,3).all():
        raise ValueError('Calibration crosses the evaluation boundary')
    priced=sample.copy()
    priced.loc[priced.reason==4,'net_r']=-1.
    stats=priced.groupby(blocks).net_r.agg(['sum','count']).reindex(range(4),fill_value=0)
    stress=float((priced.net_r-priced.extra_slip_r).mean())
    # Check stability without relying on a single unusually strong period.
    trimmed=float((stats['sum'].sum()-stats['sum'].max())/len(priced))
    supported=(len(priced)>=60 and priced.minute.floordiv(1440).nunique()>=36
               and stats['count'].min()>=8 and (stats['sum']>0).sum()>=3)
    return dict(stable=bool(supported),blocks=stats['sum'].tolist(),counts=stats['count'].tolist(),
                stress_r=stress,score=min(stress,confidence(priced),trimmed))


def confidence(sample):
    """Penalize daily uncertainty and reject dependence on a single winning day."""
    if sample.empty:
        return None
    daily=sample.groupby(sample.minute//1440).net_r.sum()
    n=len(sample)
    lower=(daily.sum()-daily.std(ddof=0)*np.sqrt(len(daily)))/n
    robust=(daily.sum()-max(0,daily.max()))/n
    return float(min(lower,robust))


def sizing(trades):
    """Separate exposure sensitivity in constant base-risk units for a serial portfolio."""
    balance=peak=worst=0.
    free=-1
    sizes=[]
    for row in trades.sort_values('minute').itertuples():
        if row.minute<free:
            raise ValueError('Sizing requires a serial trade history')
        free=row.minute+row.held
        dd=peak-balance
        multiplier=.25 if dd>=5 else .5 if dd>=3 else 1.
        sizes.append(multiplier)
        balance+=row.net_r*multiplier
        peak=max(peak,balance)
        worst=max(worst,peak-balance)
    return dict(total_r=balance,drawdown_r=worst,reduced=sum(s<1 for s in sizes))


def recovery_test(trades):
    """Parallel paper-only drawdown brake. All shadow results remain in the primary report."""
    shadow=high=balance=peak=worst=0.
    paused=False
    accepted=free=0
    for row in trades.sort_values('minute').itertuples():
        if row.minute<free:
            raise ValueError('Recovery replay needs serial positions')
        free=row.minute+row.held
        if not paused:
            accepted+=1
            balance+=row.net_r
            peak=max(peak,balance)
            worst=max(worst,peak-balance)
        shadow+=row.net_r
        high=max(high,shadow)
        if high-shadow>=5:
            paused=True
        elif high-shadow<=2:
            paused=False
    return dict(trades=accepted,paused=paused,total_r=balance,drawdown_r=worst)
