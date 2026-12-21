"""The live AI monitor is an isolated projection of the diagnostic book."""
import json
from test_agents import client, ROOT
from research_backend.app import config
from research_backend.app.markets import providers

URL = ROOT+'/live-ai'
NOW = 1797851404706


def setup_book(monkeypatch,tmp_path):
    monkeypatch.setattr(config,'MARKET_DIR',tmp_path)
    monkeypatch.setattr(providers,'now',lambda:NOW)
    path = tmp_path/'ai-data'/'paper-diagnostics'/'2026-12-21'/'book.json'
    path.parent.mkdir(parents=True)
    chart = dict(symbol='EURUSD',path=[60,15,5],state='READY',selected=True,buy=True,
                 score=.04,zone='Break retest',lower=107041,upper=107065,private='hidden')
    model = dict(symbol='EURUSD',eligible=False,cutoff=.015,floor=.02,state='PENDING',setup=chart)
    scan = dict(decided_ms=NOW-5000,policy='intraday-v1',models=dict(Forex=model),
                quotes=dict(EURUSD=dict(at=NOW-6000,bid=107053,ask=107055)),
                setups=dict(EURUSD=[chart]))
    trade = dict(model,model='Forex',decided_ms=scan['decided_ms'],state='OPEN',
                 entry=107056,stop=107000,target=107171,private='hidden')
    return path,dict(feed='mt5:MetaQuotes-Demo',order_authority=False,diagnostic_only=True,
                     trades=[trade],status='MONITORING',updated_ms=NOW,end_ms=NOW+900000,
                     scans=[dict(decided_ms=1),scan],private='hidden')


def test_monitor_links_order_without_rewriting_original_signal(monkeypatch,tmp_path):
    path,book=setup_book(monkeypatch,tmp_path)
    path.write_text(json.dumps(book))
    original = path.read_bytes()
    api=client()
    response=api.get(URL)
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    data=response.json()
    assert 'hidden' not in response.text and not data['order_authority']
    market=data['markets'][0]
    assert market['symbol']=='EURUSD' and market['ask']==107055
    route=market['routes'][0]
    assert route['path']==[60,15,5] and route['decision']=='PENDING'
    assert route['floor']==.02 and market['cutoff']==.015
    assert data['decisions'][0]['trade']['state']=='OPEN'
    assert data['decisions'][0]['trade']['entry']==107056
    assert data['fills']==1 and data['open']==1
    assert path.read_bytes()==original
    assert api.post(URL).status_code==405
    assert api.get(URL,headers={'host':'example.org'}).status_code==403


def test_empty_legacy_and_invalid_sources_never_look_live(monkeypatch,tmp_path):
    path,book=setup_book(monkeypatch,tmp_path)
    api=client()
    assert api.get(URL).json()['status']=='NO_SESSION'
    book['scans'].pop()
    path.write_text(json.dumps(book))
    assert api.get(URL).json()['markets']==[]
    for key,value in [('feed','unknown'),('order_authority',True),('diagnostic_only',False)]:
        path.write_text(json.dumps({**book,key:value}))
        assert api.get(URL).status_code==503
    path.write_text('{')
    assert api.get(URL).status_code==503


def test_monitor_recovers_updates_and_keeps_model_decisions_market_specific(monkeypatch,tmp_path):
    path,book=setup_book(monkeypatch,tmp_path)
    scan=book['scans'][-1]
    scan['setups']['GBPUSD']=[dict(path=[15,5,1],state='READY',score=.01)]
    scan['quotes']['GBPUSD']=dict(bid=126000,ask=126004,at=NOW-5200)
    scan['models']['Forex']['state']='BELOW_FLOOR'
    book['trades']=[]
    path.write_text(json.dumps(book))
    api=client()
    data=api.get(URL).json()
    assert data['markets'][0]['routes'][0]['decision']=='BELOW_FLOOR'
    assert 'decision' not in data['markets'][1]['routes'][0]
    assert len(data['decisions'])==1 and data['fills']==0
    book['status']='STOPPED'
    path.write_text(json.dumps(book))
    assert api.get(URL).json()['status']=='STOPPED'


def test_complete_chart_without_score_remains_in_history(monkeypatch,tmp_path):
    path,book=setup_book(monkeypatch,tmp_path)
    scan=book['scans'][-1]
    scan['models']['Forex']=dict(state='NO_SETUP',eligible=False,cutoff=.015)
    scan['setups']['EURUSD']=[dict(path=[15,5,1],buy=True,state='READY',zone='Sweep reclaim',filter='NO_PATTERN')]
    book['trades']=[]
    path.write_text(json.dumps(book))
    result=client().get(URL).json()['decisions']
    assert len(result)==1 and result[0]['zone']=='Sweep reclaim'
    assert result[0]['filter']=='NO_PATTERN'
    assert 'score' not in result[0] and 'trade' not in result[0] and 'decision' not in result[0]


def test_reversal_shadow_is_projected_separately_and_does_not_grant_authority(monkeypatch,tmp_path):
    path,book=setup_book(monkeypatch,tmp_path)
    path.write_text(json.dumps(book))
    version='london-reversal-2'
    root=tmp_path/'ai-data'/'reversals'/version
    root.mkdir(parents=True)
    source=dict(version=version,feed='mt5:MetaQuotes-Demo',diagnostic_only=True,order_authority=False,
                updated_ms=NOW,session_ms=NOW-60000,status='MONITORING',
                observations=[dict(hour=NOW//60000,state='WAIT_CISD',level=107000,private='hidden')])
    file=root/'shadow.json'
    file.write_text(json.dumps(source))
    api=client()
    data=api.get(URL).json()
    assert data['reversal']['latest']['level']==107000
    assert data['candidate']['status']=='UNAVAILABLE'
    candidate=root.parent/'london-reversal-3'/'shadow.json'
    candidate.parent.mkdir()
    candidate.write_text(json.dumps(dict(source,version='london-reversal-3',
        observations=[dict(hour=NOW//60000,state='REJECTED',filter='NO_M5_PAUSE',post_sweep_m5=0)])))
    check=api.get(URL).json()
    assert check['candidate']['latest']['filter']=='NO_M5_PAUSE'
    assert check['candidate']['latest']['post_sweep_m5']==0
    structure=root.parent/'london-reversal-4'/'shadow.json'
    structure.parent.mkdir()
    structure.write_text(json.dumps(dict(source,version='london-reversal-4',
        observations=[dict(hour=NOW//60000,state='REJECTED',filter='SWEEP_MISMATCH',
                           expected_sweep='GBPUSD',actual_sweep='EURUSD',eur_move=.4,private='hidden')])))
    update=api.get(URL).json()
    assert update['structure']['latest']['expected_sweep']=='GBPUSD'
    assert update['structure']['latest']['actual_sweep']=='EURUSD'
    assert update['structure']['latest']['eur_move']==.4
    assert 'hidden' not in str(update) and update['candidate']==check['candidate']
    momentum=root.parent/'london-reversal-5'/'shadow.json'
    momentum.parent.mkdir()
    momentum.write_text(json.dumps(dict(source,version='london-reversal-5',
        observations=[dict(hour=NOW//60000,state='REJECTED',filter='SLOW_10M',
                           required_pace=3.29,pace5=7.1,pace10=2.75,debug='hidden')])))
    latest=api.get(URL).json()
    assert latest['momentum']['latest']['required_pace']==3.29
    assert latest['momentum']['latest']['pace10']==2.75
    assert latest['structure']==update['structure'] and 'hidden' not in str(latest)
    persistence=root.parent/'london-reversal-6'/'shadow.json'
    persistence.parent.mkdir()
    persistence.write_text(json.dumps(dict(source,version='london-reversal-6',history_sessions=260,
        observations=[dict(hour=NOW//60000,state='REJECTED',filter='LOW_PERSISTENCE',
            history_count=100,history_rate=.02,history_days=['hidden'],clock_rate=.04)])))
    forecast=api.get(URL).json()
    assert forecast['persistence']['history_sessions']==260
    assert forecast['persistence']['latest']['history_rate']==.02
    assert forecast['persistence']['latest']['clock_rate']==.04
    assert 'hidden' not in str(forecast) and forecast['momentum']==latest['momentum']
    persistence.write_text(json.dumps(dict(source,version='london-reversal-6',order_authority=True)))
    assert api.get(URL).json()['persistence']['status']=='UNAVAILABLE'
    discovery=root.parent/'london-reversal-7'/'shadow.json'
    discovery.parent.mkdir()
    discovery.write_text(json.dumps(dict(source,version='london-reversal-7',
        observations=[dict(hour=NOW//60000,state='SIGNAL',wick=True,origin_ms=NOW-400000,
                           raid_ms=NOW-30000,smt_source='PRIOR_H1',private='hidden')])))
    report=dict(feed='exness:standard',version='london-reversal-7',order_authority=False,target_r=3,
                qualified_months=0,passed=False,five_year=dict(trades=5,net_r=-1,stress_r=-2),
                exposure_veto=2,target_fills=1,counts={'TARGET':3})
    discovery.with_name('latest.json').write_text(json.dumps(report))
    detected=api.get(URL).json()
    assert detected['discovery']['latest']['smt_source']=='PRIOR_H1'
    assert detected['discovery']['latest']['wick'] is True
    assert detected['discovery']['studies'][0]['targets']==1
    assert detected['reversal']==data['reversal'] and 'hidden' not in str(detected)
    discovery.write_text(json.dumps(dict(source,version='london-reversal-7',order_authority=True)))
    assert api.get(URL).json()['discovery']['status']=='UNAVAILABLE'
    momentum.write_text(json.dumps(dict(source,version='london-reversal-5',order_authority=True)))
    assert api.get(URL).json()['momentum']['status']=='UNAVAILABLE'
    structure.write_text(json.dumps(dict(source,version='london-reversal-4',order_authority=True)))
    assert api.get(URL).json()['structure']['status']=='UNAVAILABLE'
    assert check['reversal']==data['reversal'] and check['open']==data['open']
    candidate.write_text(json.dumps(source))
    assert api.get(URL).json()['candidate']['status']=='UNAVAILABLE'
    assert data['open']==1 and 'hidden' not in str(data)
    file.write_text(json.dumps(dict(source,order_authority=True)))
    assert api.get(URL).json()['reversal']['status']=='UNAVAILABLE'
    assert api.get(URL).json()['markets']
