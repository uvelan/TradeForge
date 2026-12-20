"""Feature availability, cost accounting, time splits and saved classifier checks."""
import json
from datetime import date

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import HTTPException

from research_backend.app.markets import data_center
from scripts import ai_features as ft, ai_train
from scripts.ai_history import digest, save


def series():
    time = np.arange(12*10080)
    bid = 100000+time%79
    return time,dict(bid_open=bid,bid_high=bid+3,bid_low=bid-2,bid_close=bid+1,
                     ask_open=bid+4,ask_close=bid+5,ticks=1+time%15)


def test_completed_buckets_do_not_see_entry_or_unfinished_parents():
    time,data = series()
    at = np.array([11*10080+15])
    before,ready = ft.features(time,data,at)
    assert ready.all() and len(before)==65
    for key in data:
        data[key][time>=at[0]] += 20000
    after,_ = ft.features(time,data,at)
    assert all(np.array_equal(before[k],after[k]) for k in before)
    data['bid_close'][at[0]-1]+=50
    changed,_ = ft.features(time,data,at)
    assert changed['m1_body']!=before['m1_body']
    assert changed['h1_body']==before['h1_body']
    assert changed['w1_body']==before['w1_body']


def test_missing_minutes_not_filled_or_used_for_outcomes():
    time,data = series()
    decision=11*10080
    keep=time!=decision+10
    full,keys,excluded=ft.dataset(time[keep],{k:v[keep] for k,v in data.items()})
    entries=full['entry_minute'].to_numpy()
    assert excluded==1 and decision not in entries and decision+15 not in entries
    assert set(keys).isdisjoint(['entry_minute','long_bps','short_bps','mid_bps','up'])
    first=entries[0]
    assert full['long_bps'][0].as_py()==pytest.approx(
        10000*(data['bid_close'][first+14]/data['ask_open'][first]-1))
    assert full['short_bps'][0].as_py()==pytest.approx(
        10000*(1-data['ask_close'][first+14]/data['bid_open'][first]))


def test_time_masks_leave_crossing_labels_out():
    validation,test=ai_train.split_times('2026-12-19')
    a,b=[(d-ai_train.EPOCH).days*1440 for d in (validation,test)]
    assert test==date(2025,12,20)
    parts=ai_train.masks(np.array([a-15,a-1,a,b-15,b-1,b]),validation,test)
    assert [np.flatnonzero(m).tolist() for m in parts]==[[0],[2,3],[5]]


def test_confidence_and_direction_metrics_are_distinct():
    x=np.array
    result=ai_train.metrics(x([1,0,0]),x([.85,.25,.52]),x([3,-5,-1]),x([-4,1,-2]),
                            x([4,-2,0]),0,.10)
    assert result['trades']==result['wins']==2
    assert result['gross_bps']==3 and result['mean_bps']==2
    assert result['accuracy']==result['baseline']==pytest.approx(2/3)


def test_lightgbm_save_and_holdout_predictions(tmp_path,monkeypatch):
    monkeypatch.setattr(ai_train,'ROUNDS',8)
    times=np.arange(6000)*15
    signal=np.random.default_rng(77).standard_normal(len(times))
    table=pa.table(dict(signal=signal,entry_minute=times,up=(signal>0).astype('int8'),
                        long_bps=signal-1,short_bps=-signal-1,mid_bps=signal))
    progress=[]
    result=ai_train.fit(tmp_path,[table],['signal'],date(1970,2,1),date(1970,2,15),
                        lambda **kw:progress.append(kw))
    metadata=json.loads((tmp_path/'evaluation.json').read_bytes())
    assert digest(tmp_path/'model.txt')==metadata['model_sha256']
    assert progress[-1]['stage']=='Scoring holdout'
    pred=pq.read_table(tmp_path/'holdout.parquet')
    assert pred.num_rows==result['result']['rows']==1680
    assert result['result']['accuracy']>.95
    assert sum(m['trades'] for m in result['monthly'])==result['result']['trades']


def test_training_refuses_partial_history_and_recovers_after_interruption(tmp_path,monkeypatch):
    monkeypatch.setattr(data_center,'ROOT',tmp_path)
    save(tmp_path/'index.json',dict(feed=ft.FEED,running=True))
    with pytest.raises(HTTPException) as exc:
        data_center.start_training()
    assert exc.value.status_code==409
    save(tmp_path/'training/current.json',dict(running=True,models=[]))
    assert not data_center.training_status()['running']
    assert 'interrupted' in data_center.training_status()['error']
