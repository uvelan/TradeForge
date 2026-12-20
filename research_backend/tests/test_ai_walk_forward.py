from datetime import date

import numpy as np
import pandas as pd
import pytest

from scripts import ai_daily_fit as daily, ai_walk_forward as wf
from research_backend.app.markets import data_center as center


def test_contiguous_history_and_purged_splits():
    dates=wf.windows('2026-12-19')
    assert len(dates)==37 and dates[-1]-dates[0]==1095
    assert set(np.diff(dates))=={30,31}
    assert wf.stamp(dates[0])=='2023-12-21' and wf.stamp(dates[-1]-1)=='2026-12-19'
    a=dates[0]
    minutes=(a+np.array([-458,-456,-455,-366,-365,-1]))*1440
    rows=pd.DataFrame(dict(minute=minutes,deadline=minutes+60,reason0=0,reason1=0))
    rows.loc[1,'deadline']=(a-455)*1440+1
    train,early=wf.samples(rows,a)
    assert train.index.tolist()==[0]
    assert early.index.tolist()==[2,3]
    rows.loc[5,'deadline']=a*1440+1
    with pytest.raises(ValueError):
        wf.samples(rows,a)


def test_resume_accepts_identical_archive_but_rejects_changed_content(tmp_path,monkeypatch):
    monkeypatch.setattr(wf,'check_index',lambda *_:None)
    base=tmp_path/'walk-forward'
    rows=[dict(symbol='EURUSD',month=month,sha256=month,bars=12) for month in ('2025-01','2025-02')]
    source=dict(feed='exness:standard',start='2021-12-20',end='2026-12-19',done=rows)
    wf.save(base/'abc'/'source.json',source)
    job=dict(complete=True,daily_models=[],run='abc')
    wf.save(base/'current.json',job)
    wf.save(tmp_path/'index.json',dict(source,updated='later',done=rows[::-1]))
    assert wf.run(tmp_path,resume=True)==job
    rows[1]['sha256']='changed'
    wf.save(tmp_path/'index.json',source)
    with pytest.raises(ValueError,match='Archive changed'):
        wf.run(tmp_path,resume=True)


def test_monthly_selection_cannot_consume_any_part_of_test():
    future=pd.DataFrame(dict(minute=[10*1440]))
    with pytest.raises(ValueError,match='future'):
        wf.select({'native':dict(ranked=future)},10,True)
    with pytest.raises(ValueError,match='future'):
        daily.choose({63:future},10,True)


def test_daily_updates_only_use_closed_days_and_count_each_day_once():
    days=np.arange(32)
    def predict(t,y):
        return daily.forecast(t,np.zeros_like(t),y,np.ones(len(t),bool),14)
    y=np.ones(32)
    before=predict(days,y)
    y[20:]=-100.
    after=predict(days,y)
    np.testing.assert_allclose(after[:21],before[:21])
    assert after[21]<before[21]
    np.testing.assert_allclose(predict(np.repeat(days,3),np.repeat(y,3))[::3],after)
    y[:5]=500.
    assert predict(days,y)[20]==pytest.approx(after[20])
    assert not np.isfinite(before[:10]).any()


def test_week_and_drawdown_do_not_reset_between_windows():
    frame=pd.DataFrame(dict(minute=np.array([4,5,6,11])*1440,score=.4,symbol=0,held=30,
                            reason=1,net_r=-1.,stress_cost=.05))
    out=wf.book([frame.iloc[:2],frame.iloc[2:]],True)
    assert (out.minute//1440).tolist()==[4,5,11]
    assert wf.stats(out)['drawdown_r']==3
    assert wf.stats(out)['stress_r']==pytest.approx(-3.15)
    assert not wf.assess(wf.book([],False),wf.windows('2026-12-19'))['passed']


def test_all_three_years_must_pass():
    dates=wf.windows('2026-12-19')
    df=pd.DataFrame(dict(minute=np.arange(dates[0],dates[-1],4)*1440,reason=0,net_r=.5,
                         stress_cost=.1,extra_slip_r=.02))
    assert wf.assess(df,dates)['passed']
    df.loc[0,'reason']=4
    assert not wf.assess(df,dates)['passed']
    assert not wf.assess(df.loc[df.minute>=dates[12]*1440],dates)['passed']


def test_new_quotes_resume_without_weekly_delay(tmp_path,monkeypatch):
    job=dict(periods=36,complete=True,end='2026-12-19',passed=False)
    monkeypatch.setattr(center,'ROOT',tmp_path)
    wf.save(tmp_path/'walk-forward/current.json',job)
    wf.save(tmp_path/'search/schedule.json',dict(enabled=True))
    assert center.search_status()['next_end']=='2026-12-20'
    calls=[]
    def run(root):
        calls.append(root)
        return dict(passed=True)
    monkeypatch.setattr(wf,'run',run)
    report=dict(end='2026-12-20',done=[dict(symbol=s,last=(date(2026,12,20)-wf.EPOCH).days*86400000)
                                      for s in center.SYMBOLS])
    center.after_sync(dict(report,done=report['done'][:-1]))
    assert not calls
    center.after_sync(report)
    assert calls==[tmp_path]
    assert not center.search_status()['enabled']
