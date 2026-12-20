import json
from io import BytesIO
from datetime import date
from zipfile import ZipFile

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import db
from research_backend.app.markets import data_center as center, mnq_archive as mnq, routes
from scripts import ai_history as history, ai_index as index


def test_tick_boundaries_and_spreads():
    bars = index.candles(np.array([1,1,59999,180000]),np.array([12,17,11,8]),np.array([13,19,14,9]))
    assert bars.num_rows == 2
    assert bars['ticks'].to_pylist() == [3,1]
    assert bars['bid_open'].to_pylist()==[12,8]
    assert bars['ask_high'].to_pylist()==[19,9]
    assert bars['bid_close'].to_pylist()==[11,8]
    assert bars['time'][1].as_py().timestamp()==180


def test_atomic_rebuild_and_real_missing_days(tmp_path,monkeypatch):
    start, end = date(2025,1,2), date(2025,1,5)
    for module in (history,index,center):
        monkeypatch.setattr(module,'ROOT',tmp_path)
        monkeypatch.setattr(module,'SYMBOLS',('XAGUSD',))
        monkeypatch.setattr(module,'window',lambda:(start,end))
    for module in (history,index):
        monkeypatch.setattr(module,'RAW',tmp_path)
    path=tmp_path/'Exness_XAGUSD_2025_01.zip'
    with ZipFile(path,'w') as z:
        z.writestr(path.with_suffix('.csv').name,'Exness,Symbol,Timestamp,Bid,Ask\n'
                   'exness,XAGUSD,2025-01-01 12:00:00.000Z,25.011,25.021\n'
                   'exness,XAGUSD,2025-01-02 15:00:00.100Z,26.010,26.023\n')
    history.save(path.with_suffix('.zip.json'),dict(through=str(end),digest=history.digest(path),
        url='https://ticks.ex2archive.com/ticks/XAGUSD/2025/01/'+path.name))
    report=index.build(True)
    assert not report['errors']
    row=center.summarize(report)['rows'][0]
    assert row['missing']==['2025-01-03'] and row['ticks']==1
    output=tmp_path/'minutes/XAGUSD/2025-01.parquet'
    output.write_bytes(b'bad')
    assert index.build(True)['done']==report['done']
    assert pq.read_table(output)['ask_close'].to_pylist()==[2602300]
    path.write_bytes(b'invalid source')
    output.write_bytes(b'bad')
    assert index.build(True)['errors'][0]['reason']=='FileNotFoundError'


def test_mnq_strict_idempotent_and_atomic(tmp_path,monkeypatch):
    monkeypatch.setattr(mnq,'STORE',tmp_path/'mnq.sqlite')
    monkeypatch.setattr(mnq,'INBOX',tmp_path)
    header='ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume,symbol\n'
    good='2024-03-01T12:00:00.000000000Z,33,1,17,18200,18203,18199,18200.25,49,MNQH4\n'
    (tmp_path/'one.csv').write_text(header+good)
    assert mnq.scan()==mnq.scan()==0
    assert mnq.status()[0]['contract']=='MNQH2024'
    for bad in ('USTEC','MNQ.c.0','MNQH4-MNQM4'):
        (tmp_path/'two.csv').write_text(header+good.replace('12:00','12:01')+good.replace('MNQH4',bad))
        assert mnq.scan()==1 and mnq.status()[0]['bars']==1
    for bad in (good.replace('200.25','200.01'),good.replace('200.25','200.5'),good.replace('33,1','34,1')):
        (tmp_path/'two.csv').write_text(header+bad)
        assert mnq.scan()==1


def test_late_month_end_rechecks_both_archives(tmp_path,monkeypatch):
    for module in (history,index):
        monkeypatch.setattr(module,'ROOT',tmp_path)
        monkeypatch.setattr(module,'RAW',tmp_path)
    days=[30]
    def response(url,timeout):
        stream=BytesIO()
        with ZipFile(stream,'w') as z:
            z.writestr('Exness_XAUUSD_2025_01.csv','Exness,Symbol,Timestamp,Bid,Ask\n'+''.join(
                f'exness,XAUUSD,2025-01-{d} 12:00:00.000Z,2500,2500.10\n' for d in days))
        stream.seek(0)
        return stream
    monkeypatch.setattr(history,'urlopen',response)
    args=('XAUUSD',date(2025,1,1),date(2025,1,30),date(2025,1,31))
    assert index.partition(*args,False)['missing']==['2025-01-31']
    days.append(31)
    assert index.partition(*args,True)['ticks']==1
    assert index.partition(*args,False)['ticks']==2
    monkeypatch.setattr(history,'urlopen',lambda *a,**kw:pytest.fail('unnecessary download'))
    assert index.partition(*args,False)['missing']==[]


def test_new_month_rejects_truncation_before_replacing_raw(tmp_path,monkeypatch):
    for module in (history,index):
        monkeypatch.setattr(module,'ROOT',tmp_path)
        monkeypatch.setattr(module,'RAW',tmp_path)
    day = date(2025,1,1)
    def response(url,timeout):
        stream=BytesIO()
        with ZipFile(stream,'w') as z:
            z.writestr('Exness_XAUUSD_2025_01.csv','Exness,Symbol,Timestamp,Bid,Ask\n'
                f'exness,XAUUSD,2025-01-01 {hour}:00:00.000Z,2500,2500.10\n')
        stream.seek(0)
        return stream
    monkeypatch.setattr(history,'urlopen',response)
    hour='15'
    first=index.partition('XAUUSD',day,day,day,False)
    hour='10'
    with pytest.raises(ValueError,match='truncate'):
        index.partition('XAUUSD',day,day,date(2025,1,2),False)
    assert history.digest(tmp_path/'Exness_XAUUSD_2025_01.zip')==first['source']['digest']


def test_local_only_queue_and_opt_in(tmp_path, monkeypatch):
    monkeypatch.setattr(db,'DATABASE',tmp_path/'test.db')
    db.initialize()
    for key in ('state','india_job','policy','ROOT'):
        monkeypatch.setattr(center,key,tmp_path/key)
    monkeypatch.setattr(mnq,'STORE',tmp_path/'missing.db')
    monkeypatch.setattr(center.providers,'env',lambda key:'')
    app=FastAPI()
    app.include_router(routes.router)
    path='/api/markets/data-center'
    client=TestClient(app,client=('127.0.0.1',1000),base_url='http://127.0.0.1:8000')
    assert client.get(path).json()['daily'] is False
    assert client.post(path+'/sync',json={}).status_code==403
    client.headers.update({'origin':'http://127.0.0.1:4180'})
    assert client.post(path+'/schedule',json={'enabled':True}).status_code==200
    stock=dict(symbol='RELIANCE',venue='NSE',isin='INE002A01018')
    assert client.post(path+'/india',json=stock).status_code>=400
    monkeypatch.setattr(center.providers,'env',lambda key:'test-token')
    assert client.post(path+'/india',json=stock).status_code==200
    result=client.get(path).json()
    assert 'test-token' not in json.dumps(result)
    assert result['job']['follow']['enabled']==1 and result['daily']
    monkeypatch.setattr(center,'launch',lambda:False)
    assert client.post(path+'/sync',json={}).status_code==409
