import numpy as np
import pandas as pd
import pytest

from scripts import ai_search as search, ai_walk_forward as wf


def test_repeated_setups_share_one_weight_and_unpriced_is_a_loss():
    from scripts.ai_cost_fit import targets
    frame = pd.DataFrame(dict(symbol=[0,0,0], minute=[1,1,2], buy=True, pair=0,
                              cost_r=.08, spread_r=.06, net_r0=[.5,.5,10.], reason0=[0,0,4]))
    y, weight = targets(frame, 0)
    assert y[0] == pytest.approx(.5 + .08/1.01)
    assert y[2] < -.9 and weight[0]+weight[1] == pytest.approx(weight[2], rel=1e-4)


def test_cost_prediction_uses_decision_costs_without_outcome_or_future_data():
    from scripts.ai_cost_fit import margins
    df = pd.DataFrame(dict(cost_r=[.08,.14], spread_r=[.06,.12], stress_cost=[.03,.05]))
    scores = margins(np.array([.2,.2]),df)
    assert scores[0] == pytest.approx(.2-.08/1.01-.03)
    assert scores[1] < scores[0]
    np.testing.assert_array_equal(scores, margins(np.array([.2,.2]),df.assign(net_r0=10)))


def test_experimental_workflow_keeps_full_standard():
    dates=wf.windows('2026-12-20')
    rows=pd.DataFrame(dict(minute=np.arange(dates[0],dates[-1],4)*1440,reason=0,net_r=.5,
                           stress_cost=.1,extra_slip_r=.02))
    assert search.MAX_DD==10 and wf.assess(rows,dates)['passed']
    rows.loc[0,'reason']=4
    assert not wf.assess(rows,dates)['passed']
    rows.reason=0
    rows.loc[rows.minute>=dates[24]*1440,'stress_cost']=.6
    assert not wf.assess(rows,dates)['passed']


def test_market_clock_uses_prior_days_and_completed_quotes_only():
    from scripts.ai_timing_fit import clock_features
    t = np.arange(60*1440)
    bid = np.full(len(t), 100000)
    q = dict(bid_close=bid, ask_close=bid+2, bid_open=bid.copy(), ask_open=bid+2,
             ticks=np.ones(len(t)), bid_high=bid+10, bid_low=bid-10)
    at = 55*1440+730
    f = pd.DataFrame(dict(idx=[at],minute=[at],buy=[True]))
    before = clock_features(f,t,q)
    for k,col in q.items():
        col[at+int(k.endswith('_open')):] += 1000
    pd.testing.assert_frame_equal(before,clock_features(f,t,q))
    assert np.isfinite(before.to_numpy()).all()
    q['bid_open'][at] += 2
    q['ask_open'][at] += 2
    assert clock_features(f,t,q).arrival.iloc[0] > before.arrival.iloc[0]


def test_gap_training_remains_chronological():
    start = 500
    f = pd.DataFrame(dict(minute=np.array([5,6,50,60,200])*1440, reason0=[4,0,4,0,0],reason1=0))
    f['deadline'] = f.minute+15
    train, early = wf.samples(f,start,include_gaps=True)
    assert train.index.tolist()==[0,1] and early.index.tolist()==[2,3]
    assert wf.samples(f,start)[0].index.tolist()==[1]
    with pytest.raises(ValueError):
        wf.samples(f.assign(deadline=start*1440+1),start,include_gaps=True)


def test_study_repeats_only_for_new_quotes_across_all_symbols():
    from scripts.ai_challenger import due
    from scripts.ai_history import SYMBOLS
    previous = dict(complete=True, passed=False, end='2026-12-20')
    start = int(np.datetime64('2026-12-21','ms').astype('int64'))
    index = dict(running=False, errors=[], end='2026-12-21',
                 done=[dict(symbol=s, last=start+60_000) for s in SYMBOLS])
    assert due(index,previous)
    assert not due(index,dict(previous,passed=True))
    assert not due(index,dict(previous,end=index['end']))
    assert not due(dict(index,running=True),previous)
    assert not due(dict(index,done=index['done'][:-1]),previous)
    index['done'][0]['last']=start-1
    assert not due(index,previous)


def test_cheaper_setups_rank_before_outcomes_are_attached():
    from scripts.ai_cost_fit import decisions
    class Flat:
        def feature_name(self):
            return ['symbol']
        def predict(self, X, num_threads):
            return np.full(len(X),.25)
    df = pd.DataFrame(dict(minute=1,symbol=0,idx=0,buy=True,strategy=[1,2],pair=0,distance=200,
                           regime=0,stress_cost=.03,cost_r=[.14,.08],spread_r=[.12,.06],
                           net_r0=[2.,-1.],net_bps0=5,held0=1,reason0=1,tie0=False))
    before = decisions(Flat(),dict(exit_id=0),df)
    after = decisions(Flat(),dict(exit_id=0),df.assign(net_r0=[-1.,2.]))
    assert before.index.tolist() == after.index.tolist() == [1]
    assert before.score.equals(after.score) and before.net_r.iloc[0] == -1.


def test_watcher_stops_on_a_complete_pass_and_respects_pause(tmp_path,monkeypatch):
    from scripts import ai_challenger as ac
    from scripts.ai_history import save
    save(tmp_path/'index.json',dict(end='2026-01-01'))
    path = tmp_path/'walk-forward'/'current.json'
    save(path,dict(passed=False))
    save(tmp_path/'search'/'schedule.json',dict(enabled=False))
    def resume(_):
        assert ac.read(tmp_path/'challengers'/'watch.json')['state']=='PAUSED'
        save(path,dict(passed=True))
    monkeypatch.setattr(ac.time,'sleep',resume)
    monkeypatch.setattr(ac,'study',lambda *a:pytest.fail('Unexpected retraining'))
    ac.watch(tmp_path)
    assert ac.read(tmp_path/'challengers'/'watch.json')['state']=='PASSED'
