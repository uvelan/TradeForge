from datetime import UTC,datetime

import numpy as np
import pandas as pd
import pytest

from research_backend.app.markets import data_center as center
from scripts import ai_search as search
from scripts.ai_history import save


def series():
    return pd.DataFrame(dict(minute=np.arange(80)*4*1440,reason=0,net_r=.4,
                             extra_slip_r=.01,stress_cost=.05))


def test_pass_requires_returns_costs_coverage_and_drawdown():
    rows=series()
    assert search.measure(rows,0)['passed']
    assert not search.measure(rows.iloc[:50],0)['passed']
    assert not search.measure(rows.assign(stress_cost=.5),0)['passed']
    rows.loc[:11,'net_r']=-1.
    assert search.measure(rows,0)['drawdown_r']==12
    assert not search.measure(rows,0)['passed']
    rows=series()
    rows.loc[10,'reason']=4
    result=search.measure(rows,0)
    assert result['unpriced']==1 and not result['passed']
    assert search.measure(rows.assign(reason=4),0)['score'] is None


def test_disallow_seeing_final_year_and_reject_weak_support(tmp_path):
    with pytest.raises(ValueError,match='Test rows'):
        search.search(pd.DataFrame({'minute':[365*1440]}),'ranking',0,tmp_path,None)
    strong=dict(passed=True,trades=70,score=1.)
    assert search.quality(strong)>search.quality(dict(passed=False,trades=90,score=100.))
    assert len(set(search.PLAN))==16


def test_weekly_loop_requires_all_instruments_and_complete_new_history():
    job=dict(end='2026-12-19',complete=True,passed=False)
    last=int(datetime(2026,12,24,tzinfo=UTC).timestamp()*1000)
    new=dict(end='2026-12-26',done=[dict(symbol=s,last=last) for s in center.SYMBOLS])
    assert center.next_search(job)=='2026-12-26'
    assert center.search_due(new,job)
    assert not center.search_due(dict(new,errors=['missing']),job)
    assert not center.search_due(dict(new,done=new['done'][:-1]),job)
    assert not center.search_due(dict(new,end='2026-12-25'),job)
    assert not center.search_due(new,dict(job,passed=True))
    assert center.next_search(dict(job,passed=True)) is None


def test_user_can_pause_and_pass_stops_repeats(tmp_path,monkeypatch):
    monkeypatch.setattr(center,'ROOT',tmp_path)
    assert center.search_status()['periods']==36
    save(tmp_path/'search/current.json',dict(complete=False,per_market=16))
    seen=[]
    def run(root):
        seen.append(root)
        return dict(passed=True)
    monkeypatch.setattr(search,'run',run)
    center.after_sync({})
    assert not seen
    center.search_schedule(center.Schedule(enabled=True))
    center.after_sync({})
    assert seen==[tmp_path] and not center.search_status()['enabled']
    center.search_schedule(center.Schedule(enabled=True))
    center.search_schedule(center.Schedule(enabled=False))
    center.after_sync({})
    assert seen==[tmp_path]


def test_does_not_repeat_same_archive(tmp_path,monkeypatch):
    monkeypatch.setattr(search.ft,'check_index',lambda _:None)
    save(tmp_path/'index.json',dict(end='2026-12-19'))
    job=dict(end='2026-12-19',run='prior',complete=True)
    save(tmp_path/'search/current.json',job)
    assert search.run(tmp_path)==job
