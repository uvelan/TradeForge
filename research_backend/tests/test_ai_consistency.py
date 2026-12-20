import numpy as np
import pandas as pd
import pytest

from scripts.ai_risk import book,friction,consistency,recovery_test
from scripts.ai_selector import rank,calibrate
from scripts.ai_fresh_check import EARLY,GAP,window


class Constant:
    def __init__(self,value):
        self.value=value

    def feature_name(self):
        return ['cost_r']

    def predict(self,x,num_threads):
        return np.full(len(x),self.value)


def test_known_cost_removed_once_and_plan_ranked_directly():
    df=pd.DataFrame([dict(cost_r=.12,spread_r=.10,minute=5,symbol=0,idx=1,buy=True,strategy=2,
                          pair=1,distance=100,regime=1)])
    for k in ['net_r','net_bps','held','reason','tie']:
        df[k+'0']=0
        df[k+'1']=1
    out=rank(Constant(.20),Constant(.24),df,stable=True)
    assert out.manage.iloc[0]==1
    assert out.score.iloc[0]==pytest.approx(.24-.12/1.01-.01)
    assert out.extra_slip_r.iloc[0]==pytest.approx(2/101)
    assert friction(df)[0]==pytest.approx(12/101)
    assert rank(Constant(.20),None,df,stable=True).score.iloc[0]==pytest.approx(.2-12/101)


def test_consistency_rejects_single_profitable_period_and_slippage():
    sample=pd.DataFrame(dict(minute=np.arange(90)*1440,reason=0,net_r=1.,extra_slip_r=.02))
    assert consistency(sample,0)['stable']
    sample.loc[31:,'net_r']=-.1
    assert not consistency(sample,0)['stable']
    sample.net_r=.01
    assert consistency(sample,0)['score']<0
    sample['score']=.03
    sample['symbol']=0
    sample['held']=5
    assert not calibrate(sample,True,first_day=0)[1]


def test_stable_book_and_paper_recovery():
    df=pd.DataFrame(dict(minute=np.arange(10)*120,held=1,score=.2,reason=0,net_r=1.,symbol=0))
    assert len(book(df,.1,stable=True))==2
    df.net_r=[-1,-1,-1,-1,-1,1,1,1,1,1]
    result=recovery_test(df)
    assert result==dict(trades=7,paused=False,total_r=-3.,drawdown_r=5.)


def test_fresh_check_window_boundaries():
    assert (window(EARLY)[1]-window(EARLY)[0]).days==183
    assert (window(GAP)[1]-window(GAP)[0]).days==183
    assert str(window(EARLY)[1])=='2018-01-01'
    assert str(window(GAP)[1])=='2021-11-01'


def test_gap_archive_creates_missing_destination(tmp_path,monkeypatch):
    from scripts import ai_fresh_check as check
    from scripts.ai_history import digest,save
    origin=tmp_path/'source'
    dest=tmp_path/'gap'
    relative='minutes/EURUSD/2021-10.parquet'
    path=origin/relative
    path.parent.mkdir(parents=True)
    path.write_bytes(b'validated example')
    row=dict(symbol='EURUSD',month='2021-10',sha256=digest(path))
    save(origin/'index.json',dict(end='2021-10-31',errors=[],done=[row]))
    monkeypatch.setattr(check,'HISTORY',origin)
    monkeypatch.setattr(check,'GAP',dest)
    monkeypatch.setattr(check,'SYMBOLS',())
    monkeypatch.setattr(check,'check_index',lambda *a,**kw:None)
    check.gap_index()
    assert digest(dest/relative)==row['sha256']
