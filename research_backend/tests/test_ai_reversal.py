"""Reversal regressions use scaled bid and ask ticks only."""
import numpy as np
import pytest

from scripts import ai_reversal as rev


def sample(side=1):
    # Previous hour swept at 1.00050. The displacement candle's low was 0.99980.
    t=np.arange(720)
    bars=[(100000,100100,99950,100020)]*8+[
        (99960,100000,99930,99990),(99990,100150,99980,100140),
        (100140,100200,100080,100100),(100100,100130,100050,100075)]
    def series(rows):
        data={}
        for k,values in zip(('open','high','low','close'),zip(*rows)):
            data['bid_'+k]=np.repeat(values,60)
        data['ask_close']=data['bid_close']+2
        return t,data
    def orient(row):
        o,h,l,c=row
        return (o,h,l,c) if side==1 else (200000-o,200000-l,200000-h,200000-c)
    hist=series([orient(row) for row in bars])
    peer=series([orient((100100,100160,100000,100120))]*12)
    ms=np.arange(720*60000,790*60000,1000)
    bid=np.full(len(ms),100020)
    bid[0]=100075
    bid[85]=99999
    bid[300:320]=100055
    bid[320]=100075
    bid[321]=100076
    bid[322:]=100077
    bid[400:]=100400
    other=np.full(len(ms),99970)
    def ticks(b):
        p=b if side==1 else 200000-b
        return ms,p,p+2
    return hist,peer,ticks(bid),ticks(other)


@pytest.mark.parametrize('side',[1,-1])
def test_intrabar_first_strict_break_then_later_tick_and_three_r(side):
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720)
    assert len(zones)==1
    first=rev.inspect(zones,720,a,b)
    assert first['state']=='SIGNAL' and first['side']==side
    assert first['signal_ms']==a[0][321]
    assert first['level']==100000+side*75
    assert first['stop']==100000-side*2
    trade=rev.simulate(first,a)
    assert trade['filled_ms']==a[0][322]
    assert trade['net_r']==3 and trade['reason']==2
    assert (trade['target']-trade['entry'])*side==3*trade['risk']+1


@pytest.mark.parametrize('side',[1,-1])
def test_paired_h1_sweep_compares_the_same_completed_hour_and_ignores_later_peer_ticks(side):
    h,p,a,b=sample(side)
    b[1][:322]=100000+side*20
    b[2][:]=b[1]+2
    assert rev.inspect(rev.contexts(h,p,720),720,a,b)['state']=='NO_SMT'
    zones=rev.contexts(h,p,720,paired=True)
    first=rev.inspect(zones,720,a,b)
    assert first['state']=='SIGNAL' and first['smt_source']=='PRIOR_H1'
    assert first['primary_ref']==first['crt'] and first['peer_ref']==100000
    assert first['signal_ms']==a[0][321]
    b[1][320]=100000
    assert rev.inspect(zones,720,a,b)['state']=='NO_SMT'


@pytest.mark.parametrize('side',[1,-1])
def test_sweep_reversal_inside_next_m5_uses_last_closed_opposing_open(side):
    h,p,a,b=sample(side)
    a[1][:300]=100000+side*65
    a[1][0]=100000+side*75
    a[1][300:309]=100000+side*65
    a[1][309:320]=100000+side*45
    a[1][309]=100000-side
    a[2][:]=a[1]+2
    zones=rev.contexts(h,p,720)
    assert rev.inspect(zones,720,a,b)['state']=='WAIT_SWEEP'
    first=rev.inspect(zones,720,a,b,wick=True)
    assert first['state']=='SIGNAL' and first['signal_ms']==a[0][321]
    assert first['level']==a[1][0] and first['stop']==100000-2*side
    prefix=lambda q:tuple(v[:322] for v in q)
    assert rev.inspect(zones,720,prefix(a),prefix(b),wick=True)==first
    assert rev.simulate(first,a)['filled_ms']==a[0][322]
    from scripts import ai_reversal_live as live
    at=first['signal_ms']
    assert live.observe(zones,720,a,b,at,at-100,discovery=True)==dict(first,observed_ms=at)
    assert live.observe(zones,720,a,b,at+100,at+1,discovery=True)['state']=='MISSED'
    a[2][321]+=50
    assert rev.inspect(zones,720,a,b,wick=True)['state']=='COST_LIMIT'
    a[2][321]-=50
    a[1][302]=100000+side*76
    assert rev.inspect(zones,720,a,b,wick=True)['state']=='WAIT_SWEEP'


@pytest.mark.parametrize('side',[1,-1])
def test_abandoned_wick_without_a_cisd_break_does_not_consume_the_hour(side):
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720,paired=True,wick=True)
    a[1][120]=100000+side*60
    a[1][130]=100000-side*5
    a[2][:]=a[1]+2
    early=rev.inspect(zones,720,*(tuple(v[:151] for v in q) for q in (a,b)),wick=True)
    assert 'signal_ms' not in early
    first=rev.inspect(zones,720,a,b,wick=True)
    assert first['state']=='SIGNAL' and first['signal_ms']==a[0][321]
    assert first['level']==a[1][0] and first['stop']==100000-side*6


def test_no_fvg_missing_minute_and_late_peer_sweep_do_not_qualify():
    h,p,a,b=sample()
    short=(np.delete(h[0],493),{k:np.delete(v,493) for k,v in h[1].items()})
    assert not rev.contexts(short,p,720)
    zones=rev.contexts(h,p,720)
    b[1][:322]=100020
    b[2][:322]=100022
    assert rev.inspect(zones,720,a,b)['state']=='NO_SMT'
    h[1]['bid_low'][600:660]=99999
    assert not rev.contexts(h,p,720)


def test_first_cross_is_causal_and_not_reused_after_invalidation_or_high_cost():
    h,p,a,b=sample()
    zones=rev.contexts(h,p,720)
    just=lambda q,n:tuple(v[:n] for v in q)
    assert rev.inspect(zones,720,just(a,321),just(b,321))['state']=='WAIT_CISD'
    assert rev.inspect(zones,720,just(a,322),just(b,322))==rev.inspect(zones,720,a,b)
    a[2][321]+=50
    assert rev.inspect(zones,720,a,b)['state']=='COST_LIMIT'
    a[1][310]=99996
    assert rev.inspect(zones,720,a,b)['state']=='INVALIDATED'


def test_tick_order_same_timestamp_gap_and_executable_stop():
    h,p,a,b=sample()
    sig=rev.inspect(rev.contexts(h,p,720),720,a,b)
    a[0][322]=a[0][321]
    a[1][350]=99990
    trade=rev.simulate(sig,a)
    assert trade['filled_ms']==a[0][323] and trade['net_r'] < -1
    missing=tuple(np.delete(v,np.arange(330,399)) for v in a)
    assert rev.simulate(sig,missing)['reason']==4
    a[2][323]+=50
    assert rev.simulate(sig,a)['state']=='EXPIRED'


def test_london_clock_strict_coverage_and_forward_replay_parity():
    from datetime import date
    from scripts import ai_reversal_live as monitor
    assert [m%1440 for m in rev.hours(date(2026,12,21))]==[420,480,540]
    assert [m%1440 for m in rev.hours(date(2026,7,1))]==[360,420,480]
    h,p,a,b=sample()
    assert rev.context_reason(h,p,720)=='NO_FVG'
    missing=(h[0][1:],{k:v[1:] for k,v in h[1].items()})
    assert rev.context_reason(missing,p,720)=='INCOMPLETE_H1'
    zones=rev.contexts(h,p,720)
    at=int(a[0][321])
    early=monitor.observe(zones,720,a,b,at-1,at-5000)
    assert early['state']=='WAIT_CISD'
    assert monitor.observe(zones,720,a,b,at+1,at-5000)['state']=='SIGNAL'
    assert monitor.observe(zones,720,a,b,at+1,at+1)['state']=='MISSED'
    assert monitor.observe(zones,720,a,b,at+11000,at-100)['state']=='MISSED'


def test_validation_sparse_rows_are_diagnostics_only():
    import pandas as pd
    from scripts import ai_reversal_study as study
    dates=study.wf.windows('2026-12-20')
    rows=pd.DataFrame([dict(minute=d*1440+425,closed_ms=(d*1440+430)*60000,reason=2,
        symbol=0,held=5,stress_cost=.05,extra_slip_r=.02,net_r=3.) for d in dates[:-1]])
    report,raw,qualified=study.evaluate(rows,dates)
    assert len(raw)==36 and qualified.empty
    assert not report['passed'] and len(report['folds'])==36
    assert report['folds'][0]['selection']['trades']==0
    assert report['folds'][1]['selection']['trades']==1


def test_live_never_fills_before_observation_and_respects_busy_book(monkeypatch):
    from scripts import ai_reversal_live as monitor
    h,p,a,b=sample()
    zones=rev.contexts(h,p,720)
    now=int(a[0][324])
    monkeypatch.setattr(monitor,'schedule',lambda _:720)
    monkeypatch.setattr(monitor,'context',lambda *_:(zones,'NO_FVG'))
    monkeypatch.setattr(monitor.live,'clock',lambda:now)
    def ticks(_,sym,start,end):
        stream=a if sym==rev.SYMBOL else b
        return tuple(v[(stream[0]>=start)&(stream[0]<end)] for v in stream)
    monkeypatch.setattr(monitor.live,'ticks',ticks)
    book=dict(observations=[])
    monitor.advance(None,book,now,now-5000)
    row=book['observations'][0]
    assert row['state']=='SIGNAL' and 'entry' not in row
    monitor.advance(None,book,now+3000,now-5000)
    assert row['state']=='OPEN' and row['filled_ms']>now
    assert len(book['observations'])==1
    row['hour']=660
    monitor.advance(None,book,now+4000,now-5000)
    assert book['observations'][-1]['state']=='BUSY'


@pytest.mark.parametrize('change',['missing','delayed','repriced','unchanged'])
def test_shadow_restart_never_rewrites_an_observed_fill(monkeypatch,change):
    from scripts import ai_reversal_live as monitor
    h,p,a,b=sample()
    signal=rev.inspect(rev.contexts(h,p,720),720,a,b)
    row=rev.simulate(signal,tuple(v[:330] for v in a))
    assert row['state']=='OPEN'
    fill=row['filled_ms'],row['entry']
    if change=='missing':
        a=tuple(v[:0] for v in a)
    elif change=='delayed':
        a=tuple(v[323:] for v in a)
    elif change=='repriced':
        a[2][322]+=1
    monkeypatch.setattr(monitor.live,'ticks',lambda *_:a)
    monkeypatch.setattr(monitor,'schedule',lambda _:840)
    now=signal['signal_ms']+rev.HOUR
    monitor.advance(None,dict(observations=[row]),now,now)
    assert (row['filled_ms'],row['entry'])==fill
    if change=='unchanged':
        assert row['state']=='TARGET' and row['net_r']==3
    else:
        assert row['state']=='UNPRICED' and row.get('net_r') is None


def test_no_repeated_attempt_and_no_late_fill_on_session_end():
    h,p,a,b=sample()
    sig=rev.inspect(rev.contexts(h,p,720),720,a,b)
    assert rev.simulate(dict(sig,observed_ms=sig['signal_ms']+11000),a)['state']=='EXPIRED'
    # A favourable crossing in the following hour cannot rescue this attempt.
    a[1][321:3600]=100050
    assert rev.inspect(rev.contexts(h,p,720),720,a,b)['state']=='WAIT_CISD'


def test_verified_h1_can_restore_context_without_inventing_a_minute():
    from scripts import ai_reversal_history as history
    h,p,a,b=sample()
    ms=np.arange(481*60000,540*60000,1000)
    bid=np.full(len(ms),99990)
    bid[:3]=[99960,100000,99930]
    q=ms,bid,bid+2
    missing=(np.delete(h[0],480),{k:np.delete(v,480) for k,v in h[1].items()})
    assert not rev.contexts(missing,p,720)
    expected=(99960,100000,99930,99990)
    assert history.recover(q,480,None)==expected
    assert history.recover(q,480,{480:expected})==expected
    assert history.recover(q,480,{480:(99960,100001,99930,99990)}) is None
    assert history.recover(q,480,{}) is None
    assert history.recover(tuple(x[301:] for x in q),480,None) is None
    missing[1]['verified_h1']={480:expected}
    assert len(rev.contexts(missing,p,720))==1 and len(missing[0])==719
    assert rev.context_reason(missing,p,720)=='NO_FVG'


@pytest.mark.parametrize('side',[1,-1])
def test_continuation_before_reclaim_and_wick_sweep(side):
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720)
    # The first low extends before the previous hour's range is reclaimed.
    a[1][300:305]=100000+side*10
    a[1][302]=100000-side*5
    a[2][:]=a[1]+2
    result=rev.inspect(zones,720,a,b)
    assert result['state']=='SIGNAL' and result['stop']==100000-side*6
    assert result['signal_ms']==a[0][321]
    assert rev.inspect(zones,720,tuple(x[:322] for x in a),b)==result
    # An opposing sweep can close inside the range ahead of the CISD break.
    a[1][299:305]=100000+side*60
    a[2][:]=a[1]+2
    assert rev.inspect(zones,720,a,b)['state']=='SIGNAL'


def test_older_intact_gap_is_available_if_newest_is_not_touched():
    h,p,a,b=sample()
    for i,prices in enumerate([(99850,99900,99800,99890),(99890,100050,99880,100020),
                               (100020,100100,99960,100040)],5):
        for field,value in zip(('open','high','low','close'),prices):
            h[1]['bid_'+field][i*60:(i+1)*60]=value
    zones=rev.contexts(h,p,720)
    assert {z['formed'] for z in zones if z['side']==1}>={480,660}
    assert rev.inspect(zones,720,a,b)['formed']==660


def test_no_interpolation_across_weekend_or_tick_outage():
    from datetime import date
    from scripts import ai_reversal_history as hist
    hour=rev.hours(date(2026,12,21))[0]
    h,p,_,_=sample()
    recent=hour-9*60
    chart=(h[0][180:]+hour-720,{k:v[180:] for k,v in h[1].items()})
    assert rev.context_reason(chart,chart,hour)=='NO_FVG_AFTER_WEEKEND'
    expected=(100,150,90,130)
    halves={recent:(100,110,90,105),recent+30:(105,150,95,130)}
    assert hist.confirmed_pair(halves,recent,expected)==expected
    assert hist.confirmed_pair(halves,recent,(100,150,91,130)) is None
    del halves[recent]
    assert hist.confirmed_pair(halves,recent,expected) is None


def test_no_lookahead_when_first_break_is_outside_range():
    h,p,a,b=sample()
    zones=rev.contexts(h,p,720)
    a[1][0]=100040
    a[1][301]=99960
    prefix=tuple(v[:301] for v in a)
    first=rev.inspect(zones,720,prefix,b)
    assert first['state']=='SIGNAL'  # the first tick reclaimed and broke
    assert rev.inspect(zones,720,a,b)==first
    a[1][300]=100041
    assert rev.inspect(zones,720,a,b)['filter']=='OUTSIDE_RANGE'


@pytest.mark.parametrize('side',[1,-1])
def test_candidate_requires_primary_sweep_and_completed_pause_before_first_break(side):
    from scripts import ai_reversal_live as monitor
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720)
    at=int(a[0][321])
    def decision(now):
        return monitor.observe(zones,720,a,b,now,at-5000,candidate=True)
    assert decision(at)['filter']=='GBP_LED_SMT'
    # Swap which pair takes its H1 reference, keeping the same EUR/USD path.
    zones[0].update(primary_ref=100000+side*5,peer_ref=100000-side*40)
    first=decision(at)
    assert first['state']=='REJECTED' and first['filter']=='NO_M5_PAUSE'
    assert decision(at+600000)==first
    # A later first break after one post-sweep M5 is valid and remains intrabar.
    a[1][321:600]=100000+side*60
    a[1][600:]=100000+side*78
    a[2][:]=a[1]+2
    assert decision(int(a[0][599]))['state']=='WAIT_CISD'
    result=decision(int(a[0][600]))
    assert result['state']=='SIGNAL' and result['post_sweep_m5']==1
    assert result['signal_ms']==a[0][600]
    assert rev.simulate(result,a)['filled_ms']==a[0][601]
    assert decision(int(a[0][615]))['state']=='MISSED'


def test_loss_review_includes_exit_but_never_post_stop_gains_or_later_equal_time_ticks():
    from scripts import ai_reversal_review as audit
    h,p,a,b=sample()
    signal=rev.inspect(rev.contexts(h,p,720),720,a,b)
    a[1][350]=99990
    a[0][351]=a[0][350]
    a[1][351]=100500
    trade=rev.simulate(signal,a)
    stats=audit.path_metrics(trade,a)
    assert stats['exit_spread_points']==a[2][350]-a[1][350]
    assert stats['best_r']<0 and stats['worst_r']==trade['net_r']
    assert stats['later_target_before_deadline']
    assert stats['path']=='never above executable breakeven'


@pytest.mark.parametrize('side',[1,-1])
def test_pair_forecast_is_symmetric_scale_independent_and_uses_only_closed_hours(side):
    weak=[(100,115,85,92),(92,105,84,90),(90,99,83,86)]
    strong=[(100,115,85,110),(110,125,95,120),(120,135,105,130)]
    def orient(rows,scale):
        return [tuple(scale*v for v in ((o,h,l,c) if side>0 else (200-o,200-l,200-h,200-c)))
                for o,h,l,c in rows]
    a,b=orient(weak,1),orient(strong,10)
    ref=100-side*20
    assert rev.forecast_pair(a,b,side,ref,10*ref)['expected_sweep']=='EURUSD'
    assert rev.forecast_pair(b,a,side,10*ref,ref)['expected_sweep']=='GBPUSD'
    assert rev.forecast_pair(a,a,side,ref,ref)['expected_sweep'] is None
    assert rev.forecast_pair(a,b,side,ref,10*(100+side*30))['expected_sweep'] is None
    assert rev.forecast_pair([(100,100,100,100)]*3,b,side,ref,10*ref)['expected_sweep'] is None
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720,structure=True)
    future=(np.r_[h[0],720],{k:np.r_[v,9000000] for k,v in h[1].items()})
    check=rev.contexts(future,p,720,structure=True)
    assert zones[0]['expected_sweep']==check[0]['expected_sweep']=='GBPUSD'
    assert zones[0]['eur_distance']==check[0]['eur_distance']


@pytest.mark.parametrize('side',[1,-1])
def test_structural_first_break_retains_pause_and_requires_reclaim_without_future_ticks(side):
    from scripts import ai_reversal_live as monitor
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720,structure=True)
    def at(i):
        return monitor.observe(zones,720,a,b,int(a[0][i]),int(a[0][0]),structure=True)
    assert at(321)['filter']=='NO_M5_PAUSE'
    a[1][321:600]=100000+side*60
    a[1][600:]=100000+side*78
    a[2][:]=a[1]+2
    b[1][601:]=100000+side*20
    assert at(600)['filter']=='NO_PAIR_RECLAIM'
    assert at(602)['filter']=='NO_PAIR_RECLAIM'
    b[1][600]=100000+side*20
    b[2][:]=b[1]+2
    assert at(600)['state']=='SIGNAL'
    assert at(600)['actual_sweep']=='GBPUSD'
    assert at(616)['state']=='MISSED'
    zones[0]['peer_boundary']=100000-side*50
    assert at(600)['filter']=='NO_FRESH_SWEEP'
    zones[0]['expected_sweep']='EURUSD'
    assert at(600)['filter']=='SWEEP_MISMATCH'
    zones[0]['expected_sweep']=None
    assert at(600)['filter']=='STRUCTURE_UNCLEAR'


def pace_case(side=1):
    t=np.arange(0,721000,1000)
    bid=100000+side*(np.minimum(t,600000)//10000)
    ask=bid+2
    row=dict(state='SIGNAL',side=side,level=100000+side*59,stop=100000-side*40,
             signal_ms=600000,signal_bid=int(bid[600]),signal_ask=int(ask[600]),prior_spread=2)
    return row,(t,bid,ask)


@pytest.mark.parametrize('side',[1,-1])
def test_momentum_uses_only_signal_quote_and_rechecks_later_execution(side):
    row,stream=pace_case(side)
    sig=rev.momentum_decision(row,stream)
    assert sig['state']=='SIGNAL' and sig['pace5']==sig['pace10']==6
    result=rev.simulate(sig,stream)
    assert result['state']=='OPEN' and result['filled_ms']==601000
    mark=stream[1 if side>0 else 2][600]
    assert sig['needed_points']==side*(result['target']-mark)
    # A different quote in the same millisecond cannot alter the original decision.
    stream[0][601]=600000
    for v in stream[1:]:
        v[601:]+=side*40
    assert rev.momentum_decision(row,stream)==sig
    assert rev.simulate(sig,stream)['filter']=='FILL_PACE'
    assert rev.simulate(row,stream)['state']=='OPEN'


def test_momentum_rejects_a_spike_fading_move_insufficient_speed_and_data_gaps():
    row,(t,b,a)=pace_case()
    def check(prices):
        return rev.momentum_decision(row,(t,prices,prices+2))['filter']
    assert check(np.where(t<600000,100000,b))=='ONE_MINUTE_SPIKE'
    assert check(np.where(t==540000,100061,b))=='FADING_MOVE'
    assert check(np.where(t==300000,100050,b))=='SLOW_5M'
    assert check(np.where(t==0,100020,b))=='SLOW_10M'
    keep=(t<100000)|(t>180000)
    assert rev.momentum_decision(row,(t[keep],b[keep],a[keep]))['filter']=='MOMENTUM_GAP'
    veto=dict(row,state='REJECTED',filter='NO_PAIR_RECLAIM')
    assert rev.momentum_decision(veto,(t,b,a))==veto


@pytest.mark.parametrize('side',[1,-1])
def test_forward_pace_requires_structure_and_never_rescues_an_early_rejection(side):
    from scripts import ai_reversal_live as monitor
    h,p,a,b=sample(side)
    zones=rev.contexts(h,p,720,structure=True)
    # Historical momentum can be strong but an early first break is consumed.
    early=monitor.observe(zones,720,a,b,int(a[0][700]),int(a[0][0]),momentum=True)
    assert early['filter']=='NO_M5_PAUSE' and 'required_pace' not in early
    a[1][321:600]=100000+side*60
    a[1][600:]=100000+side*78
    a[2][:]=a[1]+2
    b[1][600:]=100000+side*20
    b[2][:]=b[1]+2
    now=int(a[0][600])
    row=monitor.observe(zones,720,a,b,now,int(a[0][0]),momentum=True)
    assert row['filter']=='SLOW_10M' and row['pace10']<row['required_pace']<=row['pace5']
    assert row==monitor.observe(zones,720,a,b,now+200000,int(a[0][0]),momentum=True)
    assert monitor.observe(zones,720,a,b,now,int(a[0][0]),structure=True)['state']=='SIGNAL'


@pytest.mark.parametrize('side',[1,-1])
def test_prior_move_requires_complete_coverage_and_target_before_stop(side):
    from scripts.ai_reversal_review import prior_move
    t=np.arange(0,61*rev.MINUTE,rev.MINUTE)
    b=np.full(len(t),100000)
    b[2]+=side*150
    assert prior_move((t,b,b+2),0,side,150,50)==1
    b[1]-=side*50
    assert prior_move((t,b,b+2),0,side,150,50)==0
    assert prior_move((t[:-1],b[:-1],b[:-1]+2),0,side,150,50) is None
    assert prior_move((t[::2],b[::2],b[::2]+2),0,side,150,50) is None


@pytest.mark.parametrize('side',[1,-1])
def test_history_matching_is_asof_and_uses_first_barrier_not_later_recovery(side):
    from datetime import date,timedelta
    from scripts import ai_reversal_forecast as model
    day=date(2026,12,21)
    start=rev.hours(day)[0]*rev.MINUTE
    row,(t,b,a)=pace_case(side)
    signal=rev.momentum_decision(dict(row,signal_ms=start+600000),(t+start,b,a))
    history=model.History()
    def add(d,stop=False):
        times=np.arange(0,75*rev.MINUTE,10000)
        bid=100000+side*(np.minimum(times,600000)//10000)
        if stop:
            bid[61]=100000-side*60
        bid[62:]=100000+side*500
        q=(times+rev.hours(d)[0]*rev.MINUTE,bid,bid+2)
        history.add(d,[q,q])
    days=[day-timedelta(days=i) for i in range(1,180) if (day-timedelta(days=i)).weekday()<5]
    for d in days[:99]:
        add(d)
    q=(t+start,b,a)
    add(day)
    add(day+timedelta(days=1))
    assert history.decide(signal,q,q)['filter']=='SHORT_HISTORY'
    add(days[99])
    result=history.decide(signal,q,q)
    assert result['state']=='SIGNAL' and result['history_hits']==100
    assert result['history_count']==100 and max(result['history_days'])<str(day)
    assert rev.simulate(result,q,history=history)['state']=='OPEN'
    # Remove everything after the trigger. Later ticks cannot change the match.
    prefix=tuple(v[:601] for v in q)
    assert history.decide(signal,prefix,prefix)==result
    assert rev.simulate(result,q)['filter']=='HISTORY_UNAVAILABLE'
    duplicate=dict(result,history_days=result['history_days'][:1]*100)
    assert rev.simulate(duplicate,q,history=history)['filter']=='FILL_SHORT_HISTORY'
    for d in days[:100]:
        add(d,stop=True)
    veto=history.decide(signal,q,q)
    assert veto['history_stops']==100 and veto['history_hits']==0
    assert veto['filter']=='LOW_PERSISTENCE'
    assert rev.simulate(result,q,history=history)['filter']=='FILL_LOW_PERSISTENCE'
    blocked=history.decide(dict(signal,state='REJECTED',filter='SLOW_10M'),q,q)
    assert blocked['filter']=='SLOW_10M' and blocked['history_hits']==0


def test_matching_orders_market_features_without_access_to_labels():
    from scripts import ai_reversal_forecast as model
    features=np.arange(110,dtype=float).reshape(-1,1)
    order=model.nearest(features,np.array([105.]))
    assert len(set(order))==100 and order[0]==105 and 0 not in order
    assert model.nearest(features*100,np.array([10500.])).tolist()==order.tolist()


def test_persistence_requires_both_barrier_and_cost_support():
    from scripts.ai_reversal_forecast import veto
    row=dict(history_count=100,history_hits=15,history_stops=45,history_stress=.1)
    assert veto(row)=='LOW_PERSISTENCE'
    row.update(history_hits=16,history_stress=0.)
    assert veto(row)=='HISTORY_COST'
    assert veto(dict(row,history_stress=.01)) is None


@pytest.mark.parametrize('side',[1,-1])
def test_historical_outcome_reproduces_simulator_and_refuses_missing_ticks(side):
    from scripts.ai_reversal_forecast import geometry,outcome
    row,(t,b,a)=pace_case(side)
    t=np.arange(0,71*rev.MINUTE,1000)
    b=np.pad(b,(0,len(t)-len(b)),mode='edge')
    limits=geometry(row,int(b[601]),int(b[601]+2))
    end=rev.deadline_ms(row)
    for move in (15,600,-500):
        b[602:]=b[601]+side*move
        q=(t,b,b+2)
        trade=rev.simulate(row,q)
        hit,stop,stress=outcome(q,t[601],end,limits)
        assert hit==(trade['state']=='TARGET') and stop==(trade['state']=='STOP')
        assert stress==pytest.approx(trade['net_r']-trade['stress_cost'])
        assert outcome(tuple(v[:800] for v in q),t[601],end,limits) is None
