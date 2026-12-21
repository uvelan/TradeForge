"""Timing, market structure and admission of the live three-chart policy."""
import numpy as np
import pytest

from scripts import ai_top_down as charts


def trend(high=15, mid=5, low=1, pattern='break', buy=True):
    # Three trending higher bars, with consolidation just before the break.
    start = 6*high
    t = np.arange(start+2*mid)
    closing = 100000 + np.minimum(t, start-1)*2
    opening = closing-2
    h, l = closing+4, opening-4
    key = h[start-1]
    if pattern == 'sweep':
        key = min(l[start-4*mid:start])
        l[start] = key-15
        closing[start+mid-1] = opening[start]+1
    elif pattern == 'gap':
        h[start-2*mid:start-mid] = key-20
        closing[start-2*mid:start-mid] = key-25
        opening[start-2*mid:start-mid] = key-25
        l[start-2*mid:start-mid] = key-30
        l[start:start+mid] = key+20
        opening[start:start+mid] = key+21
    else:
        l[start] = key-8
    if pattern != 'sweep':
        closing[start:start+mid] = key+32
        h[start:start+mid] = key+35
    entry = start+mid
    closing[entry:] = key+2
    opening[entry:] = key-1
    l[entry:] = key-2
    h[entry:] = key+4
    if not buy:
        opening, h, l, closing = [200000-x for x in (opening, l, h, closing)]
    data = dict(bid_open=opening, bid_close=closing, bid_low=l, bid_high=h)
    return t, data, entry+low


@pytest.mark.parametrize('path', [(15,5,1), (60,15,5), (240,60,15)])
@pytest.mark.parametrize('buy', [True, False])
def test_ladders_require_ordered_closed_bars_and_do_not_reuse(path, buy):
    t,d,at = trend(*path, buy=buy)
    def read(m):
        return charts.inspect_path(t,d,m,path)
    assert read(at-path[-1])['state'] == 'WAIT_RETEST'
    setup = read(at)
    assert setup['state'] == 'READY' and setup['buy'] is buy
    assert setup['momentum_end'] < setup['confirmed'] < setup['trigger'] == at
    assert setup['zone'] == 'Break retest'
    d['bid_high'][at:] = 500000
    d['bid_close'][at:] += 100
    assert read(at) == setup
    assert read(at+path[-1])['state'] != 'READY'


@pytest.mark.parametrize('pattern, label', [('sweep','Sweep reclaim'),('gap','Fair value gap')])
def test_market_selects_area(pattern, label):
    t,d,at = trend(pattern=pattern)
    assert charts.inspect_path(t,d,at,(15,5,1))['zone'] == label


def test_no_signal_after_gap_failed_retest_or_neutral_momentum():
    t,d,at = trend()
    path = (15,5,1)
    keep = t != at-2
    assert charts.inspect_path(t[keep],{k:v[keep] for k,v in d.items()},at,path)['state']=='DATA_GAP'
    d['bid_close'][at-1] -= 100
    d['bid_low'][at-1] -= 100
    assert charts.inspect_path(t,d,at+1,path)['state']=='INVALIDATED'
    d['bid_open'][:] = d['bid_close'][:] = 100000
    assert charts.inspect_path(t,d,at,path)['state']=='WAIT_MOMENTUM'


def test_signal_cannot_override_chart_or_chase_price():
    from scripts.ai_paper import advance, decide, MINUTE
    t,d,at = trend()
    now = at*MINUTE+3000
    chart = charts.inspect_path(t,d,at,(15,5,1))
    chart['symbol'] = 'EURUSD'
    choice = dict(symbol='EURUSD', buy=True, distance=100, pair=0, manage=0,
                  score=1., strategy=1)
    bid = int(d['bid_close'][at-1])
    def attempt(proof, price=bid):
        return decide('Forex',dict(choice,setup=proof),dict(cutoff=.05,eligible=False),
                      .01,[],now,now-1,bid=price,ask=price+1)
    for invalid in (None,dict(chart,state='WAIT_RETEST'),dict(chart,buy=False),
                    dict(chart,trigger=at-1),dict(chart,symbol='GBPUSD'),dict(chart,path=[60,15,5])):
        assert attempt(invalid)['state'] != 'PENDING'
    assert attempt(chart,bid+100)['state'] == 'LEFT_ZONE'
    p = attempt(chart)
    assert p['state'] == 'PENDING'
    advance(p,[(now+1,bid+100,bid+101)],now+5)
    assert p['state'] == 'EXPIRED' and 'entry' not in p


def test_model_ranks_aligned_paths_and_ignores_higher_opposite_score(monkeypatch):
    import pandas as pd
    from scripts import ai_forward as forward
    at = 110
    symbol = 'XAUUSD'
    paths = [dict(path=path, symbol=symbol, state='READY', momentum=1.5, momentum_end=60,
                  confirmed=105, trigger=at, expires=120, buy=True, lower=100000, upper=103000)
             for path in ([60,15,1],[60,15,5])]
    def signals(s,i,pair,*args,**kwargs):
        assert pair in (0,1)
        return pd.DataFrame(dict(minute=at,symbol=i,pair=pair,buy=[False,True],
                                 score=[.9,.11+pair*.02],distance=10000,strategy=1,manage=0))
    monkeypatch.setattr(forward.op,'opportunities',signals)
    monkeypatch.setattr(forward.risk,'context',lambda *_: None)
    monkeypatch.setattr(forward.risk,'admissible',lambda df: df.score>0)
    monkeypatch.setattr(forward,'project',lambda *_: None)
    monkeypatch.setattr(forward.selector,'predictions',lambda df,**kwargs: df)
    monkeypatch.setattr(forward.risk,'evidence',
                        lambda df,_: df.assign(base_score=df.score,floor=.02))
    model = dict(heads=[],meta=dict(regimes={},entry={}),prior=None)
    history = {s:(np.arange(at+1),{}) for s in ('XAUUSD','XAGUSD')}
    choice,_ = forward.forecast('Gold',model,history,at,{symbol:paths})
    assert choice['pair']==1 and choice['setup']['path']==[60,15,5]
    assert choice['buy'] and choice['score']==.13
    assert paths[0]['score']==.11 and paths[1]['selected']


def test_opposing_entries_abstain_and_are_visible_in_report(monkeypatch):
    from scripts.ai_paper_report import chart_report
    def inspect(t,d,at,path):
        buy = path[0]==15
        return dict(path=path,buy=buy,momentum=1 if buy else -1,
                    lower=99990 if buy else 99996,upper=100010 if buy else 100014,
                    state='READY',zone='Break retest')
    monkeypatch.setattr(charts,'inspect_path',inspect)
    result = charts.evaluate({'EURUSD':(None,None)}, {'EURUSD':dict(bid=100000,ask=100002)}, 110)
    assert all(r['state']=='CONFLICT' for r in result['EURUSD'])
    page = chart_report(dict(setups=result,models={},decided_ms=0))
    assert 'Opposing signals' in page and 'M15 → M5 → M1' in page and 'H4 → H1 → M15' in page


def test_historical_training_features_match_live_at_each_decision():
    from scripts import ai_chart_fit as fit
    rng = np.random.default_rng(42)
    t = np.arange(4300)
    close = 100000+rng.integers(-15,16,size=len(t)).cumsum()
    opening = np.r_[close[0],close[:-1]]
    data = dict(ticks=np.full(len(t),10),bid_open=opening,bid_close=close,
                bid_high=np.maximum(opening,close)+5,bid_low=np.minimum(opening,close)-5,
                ask_open=opening+1)
    t = np.delete(t,2000)
    data = {k:v[t] for k,v in data.items()}
    result = fit.observations('EURUSD',t,data)
    expected = set()
    for i,at in enumerate(t):
        q = {'EURUSD':dict(bid=data['bid_open'][i], ask=data['ask_open'][i])}
        routes = charts.evaluate({'EURUSD':(t,data)},q,int(at))['EURUSD']
        for r in routes:
            if r['state']=='READY':
                expected.add((at,charts.pair_for(r['path']),r['buy'],tuple(r['path']),r['zone']))
    assert len(expected)>10
    assert {(r.minute,r.pair,r.buy,charts.PATHS[r.route],fit.ZONES[r.area]) for r in
            result.itertuples()} == expected


def test_training_keeps_valid_trigger_despite_later_missing_bars():
    from scripts import ai_chart_fit as fit
    t,d,at = trend()
    d.update(ask_open=d['bid_open']+1,ticks=np.ones(len(t)))
    d['bid_open'][at]=d['bid_close'][at-1]
    d['ask_open'][at]=d['bid_open'][at]+1
    rows = fit.observations('EURUSD',t[:at+1],{k:v[:at+1] for k,v in d.items()})
    assert any(rows.minute==at)


def test_direct_retests_keep_execution_costs_and_distinct_pattern_id():
    from scripts import ai_opportunities as op
    from scripts.ai_execution import Costs
    import pandas as pd
    t = np.arange(600)
    mid = 100000+t
    data = dict(ticks=np.full(len(t),20),bid_open=mid,bid_low=mid-12,bid_high=mid+14,
                bid_close=mid+1,ask_open=mid+1)
    def get():
        return op.opportunities('EURUSD',0,0,t,data,t,data,Costs(),0,balanced=True,
                                retests=pd.Series([1,-1],index=[441,442]))
    result = get()
    assert list(result.minute)==[441,442] and list(result.buy)==[True,False]
    assert set(result.strategy)=={len(op.FAMILIES)}
    data['ask_open'][441]+=100
    assert list(get().minute)==[442]


def test_same_chart_compares_all_adjusted_scores_before_selecting(monkeypatch):
    import pandas as pd
    from scripts import ai_forward as forward
    at = 110
    proof = dict(path=[60,15,5],symbol='XAUUSD',state='READY',buy=True,lower=50,upper=100,
                 trigger=at,confirmed=105,expires=120,momentum_end=60,momentum=.9)
    rows = pd.DataFrame(dict(minute=at,symbol=0,pair=1,buy=True,score=[.055,.045],
                             distance=5000,strategy=[0,9],manage=0))
    monkeypatch.setattr(forward.op,'opportunities',lambda *_args,**_kwargs:rows)
    monkeypatch.setattr(forward.risk,'context',lambda *_:None)
    monkeypatch.setattr(forward.risk,'admissible',lambda df:df.score>0)
    monkeypatch.setattr(forward,'project',lambda *_:None)
    monkeypatch.setattr(forward.selector,'predictions',lambda df,**kwargs:df)
    monkeypatch.setattr(forward.risk,'evidence',lambda df,_:
                        df.assign(base_score=df.score,score=df.score.where(df.strategy==9,.001),floor=.04))
    model=dict(heads=[],meta=dict(regimes={},entry={}),prior=None)
    history={s:(np.arange(at+1),{}) for s in ('XAUUSD','XAGUSD')}
    choice,floor=forward.forecast('Gold',model,history,at,{'XAUUSD':[proof]})
    assert choice['strategy']==9 and choice['score']==.045 and floor==.04
    assert proof['score']==.045 and proof['strategy']=='CISD'


def test_late_long_hold_cannot_suppress_shorter_valid_path(monkeypatch):
    import pandas as pd
    from scripts import ai_forward as forward
    at=1160
    paths=[dict(path=p,symbol='XAUUSD',state='READY',buy=True,lower=50,upper=100,
                trigger=at,confirmed=1155,expires=1170,momentum_end=1140,momentum=.9)
           for p in ([60,15,1],[60,15,5])]
    rows=pd.DataFrame(dict(minute=at,symbol=0,pair=[0,1],buy=True,score=[.055,.09],
                           distance=5000,strategy=0,manage=0))
    monkeypatch.setattr(forward,'candidates',lambda *_:rows)
    monkeypatch.setattr(forward.risk,'evidence',lambda df,_:df.assign(base_score=df.score,floor=.04))
    choice,_=forward.forecast('Gold',dict(prior=None),{},at,{'XAUUSD':paths})
    assert choice['pair']==0 and paths[1]['filter']=='SESSION_LIMIT'


def test_ready_chart_without_pattern_is_explained_and_never_scored():
    from scripts import ai_forward as forward
    t=np.arange(601)
    data=dict(ticks=np.full(len(t),15))
    for side,offset in [('bid',0),('ask',1)]:
        for field,delta in [('open',0),('close',0),('high',10),('low',-10)]:
            data[side+'_'+field]=np.full(len(t),100000+offset+delta)
    route=dict(path=[15,5,1],buy=True,state='READY')
    result=forward.forecast('Gold',{},dict(XAUUSD=(t,data),XAGUSD=(t,data)),600,{'XAUUSD':[route]})
    assert result is None and route['filter']=='NO_PATTERN' and 'score' not in route


def test_cost_veto_is_distinct_from_no_matching_pattern():
    from scripts import ai_opportunities as op
    from scripts.ai_execution import Costs
    t=np.arange(601)
    mid=100000+t
    data=dict(ticks=np.full(len(t),10),bid_open=mid,bid_close=mid+1,
              bid_high=mid+1,bid_low=mid-2,ask_open=mid+100)
    trace={}
    result=op.opportunities('EURUSD',0,0,t,data,t,data,Costs(),0,balanced=True,
                            decision_minute=600,trace=trace)
    assert result is None and trace['filter']=='COST_LIMIT'
