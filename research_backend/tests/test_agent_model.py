"""Historical inference is optional, point-in-time and separate from execution."""
from collections import Counter
from types import SimpleNamespace
import json

import httpx
import pytest
from fastapi import HTTPException

from research_backend.app import agent_entries, agent_model, agent_exits, agent_participation
from research_backend.app.agent_replay import MINUTE
from scripts import replay_context
from test_agents import client, ROOT
from test_agent_exits import session


def test_replay_restores_bse_snapshot_without_nse_competitor(tmp_path,monkeypatch):
    from research_backend.app import agents
    monkeypatch.setattr(agent_model.config,'MARKET_DIR',tmp_path)
    monkeypatch.setattr(agents.agent_replay,'replay',lambda *_:dict(truncated=False,
        sessions=[dict(id=v,venue=v,symbol='RELIANCE') for v in ('NSE','BSE')]))
    monkeypatch.setattr(agent_model,'decision_engine',lambda *_:lambda *_:None)
    def enrich(rows,*args,**kwargs):
        for row in rows:
            row['adaptive']=dict(competing=len(rows)>1)
            row['model']=dict(available=True)
    monkeypatch.setattr(agent_entries,'enrich',enrich)
    api=client()
    api.headers['origin']='http://127.0.0.1:4180'
    saved=api.post(ROOT+'/model-replay',json=dict(day='2025-01-10',scope='BSE',provider='ollama'))
    assert saved.status_code==200
    restored=api.get(ROOT+'/replay?day=2025-01-10&model_scope=BSE').json()
    assert restored['saved_model']==saved.json()


def test_mixed_evidence_blocks_every_provider_call(monkeypatch):
    calls=[]
    def prepare(session,row,settings,agreement,variants):
        row['model']=dict(available=session=='complete')
        if row['model']['available']:
            variants['model'][False,'RELIANCE'][1].append('eligible')
    monkeypatch.setattr(agent_entries,'_prepare',prepare)
    monkeypatch.setattr(agent_entries,'_resolve',lambda batches,settings,*,decide,**kw:decide() if decide else None)
    rows=[dict(id=id_,venue='BSE') for id_ in ('complete','missing')]
    with pytest.raises(HTTPException) as error:
        agent_entries.enrich(rows,str,{},{},False,decide=lambda:calls.append('paid request'))
    assert error.value.status_code==409 and not calls


def test_only_verified_exchange_holiday_can_be_omitted(monkeypatch):
    monkeypatch.setattr(replay_context.daily_history,"gaps",lambda *_:["2026-11-24","2026-11-25"])
    for venue, n in [("NSE",2),("BSE",1),("FX",2)]:
        assert len(replay_context.missing_sessions(SimpleNamespace(venue=venue),None,None,[])) == n


def test_partial_clearance_requires_higher_net_and_target():
    s = session([10017]*60)
    proof = dict(estimate=11,close=10017,edge=10012)
    assert agent_participation.clearance(s,proof,1,adaptive=True) == "half_clearance"
    proof["edge"] = 10011
    assert agent_participation.clearance(s,proof,1) == "clearance"
    assert agent_participation.clearance(s,proof,1,adaptive=True) is None
    assert agent_exits.screen(s,59,"BUY",proof,1,15,adaptive=True) is None
    assert proof["minimum_net"] == 6 and proof["gross_target"] == 17
    e = agent_exits.evaluate(session([10000,10014,10017,10012]),0,"BUY",proof,1,15,targeted=True)
    assert e["held"] == 2 and e["exit_reason"] == "target"


def test_adaptive_fx_locks_range_target_and_fills_after_close():
    s = session([10000,10000,10000,10000,10023]*4,"FX")
    for b in s["bars"]:
        b[2] = 10048
    p = dict(estimate=11,edge=9980,support=["M15","H1","D1","H4"],typical_range=47)
    assert agent_exits.screen(s,19,"BUY",p,1000,5,adaptive=True) is None
    assert p["gross_target"] == 36
    path = session([10000,10030,10034,10040,10010,10016],"FX")
    path["bars"][4][1] = 10037
    e = agent_exits.evaluate(path,0,"BUY",p,1000,5,targeted=True)
    assert (e["held"],e["closing"],e["exit_mark"]) == (3,10037,10040)
    p.update(typical_range=20,support=["M15","H1","H4"])
    assert agent_exits.screen(s,19,"BUY",p,1000,5,adaptive=True) == "reward"
    assert p["gross_target"] == 28


def sample():
    s = session([10004]*20+[10025,10040,10010,10000,10001],"FX")
    s.update(symbol="GBPUSD",id="private")
    p = dict(estimate=11,minimum_net=11,expected_net=12,edge=9990,impulse=25,
             gross_target=36,typical_range=47,clearance=14,support=["M15","H1","D1","H4"])
    return s,p


@pytest.mark.parametrize("provider", ["openai","ollama"])
def test_provider_contract_and_no_future_fields(monkeypatch,provider):
    monkeypatch.setenv("TRADEFORGE_OPENAI_API_KEY","unit-secret")
    monkeypatch.setenv("TRADEFORGE_OLLAMA_MODEL","gemma3:4b")
    s,p = sample()
    def handle(req):
        data = json.loads(req.content)
        assert "GBPUSD" not in req.content.decode() and "private" not in req.content.decode()
        answer = json.dumps(dict(action="QUICK",reason="Limited follow-through"))
        if provider == "openai":
            assert str(req.url) == "https://api.openai.com/v1/responses"
            assert req.headers["authorization"] == "Bearer unit-secret" and data["store"] is False
            assert data["text"]["format"]["strict"]
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message",
                "content":[{"type":"output_text","text":answer}]}]})
        assert req.url.host == "127.0.0.1" and "authorization" not in req.headers
        return httpx.Response(200,json={"done":True,"message":{"content":answer}})
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        engine = agent_model.decision_engine(http,provider)
        assert engine(s,19,"BUY","m15_m1",p,1000)["target"] == 17
    before = agent_model.evidence(s,19,"BUY","m15_m1",p,1000)
    s["bars"][20][4] = 1
    assert agent_model.evidence(s,19,"BUY","m15_m1",p,1000) == before


@pytest.mark.parametrize("action,hold", [("SKIP",None),("QUICK",1),("RANGE",2)])
def test_decision_changes_settlement(monkeypatch,action,hold):
    monkeypatch.setenv("TRADEFORGE_OLLAMA_MODEL","gemma3:4b")
    monkeypatch.setattr(agent_model,"infer",lambda *_,**kw:dict(action=action,reason="Review"))
    s,p = sample()
    result=dict(signals=[],decisions=[],rejected=Counter(),reward_checks=[],overlapping=0,cooling=0,horizon=5)
    batches={20*MINUTE:[("m15_m1",s,19,"BUY",p,result,{})]}
    agent_entries._resolve(batches,dict(capital=1000000,quantity=1000,override=None),
                           targeted=True,decide=agent_model.decision_engine(None,"ollama"))
    assert result["decisions"][0]["action"] == action
    if hold:
        assert result["signals"][0]["held"] == hold
    else:
        assert not result["signals"] and result["rejected"]["model_skip"] == 1


def test_no_fallback_to_rules_on_invalid_output_or_missing_cloud_consent():
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={
            "done":True,"message":{"content":'{"action":"BUY","reason":"unsupported"}'}}))) as http:
        with pytest.raises(HTTPException) as err:
            agent_model.infer(http,"ollama","fake",{"market":"forex","side":"BUY"})
        assert err.value.status_code == 502
    response = client().post(ROOT+"/model-replay",headers={"Origin":"http://127.0.0.1:4180"},
                             json=dict(day="2025-01-10",provider="openai",scope="ALL"))
    assert response.status_code == 403


def test_saved_decisions_require_matching_data_size_costs_and_scope(monkeypatch,tmp_path):
    monkeypatch.setattr(agent_model.config,"MARKET_DIR",tmp_path)
    rows = [{"id":"test","adaptive":{"checks":1},"model":{"decisions":[]}}]
    cash = {"quantity":1,"override":None}
    data = agent_model.save(rows,cash,{},"ALL","ollama")
    assert data["version"] == 4 and agent_model.saved(rows,cash,{},"ALL",version=3) is None
    assert agent_model.saved(rows,cash,{},"ALL") == data
    assert agent_model.saved(rows,dict(cash,quantity=2),{},"ALL") is None
    assert agent_model.saved(rows,dict(cash,override=0),{},"ALL") is None
    assert agent_model.saved(rows,cash,{},"NSE") is None
    assert agent_model.saved([dict(rows[0],adaptive={"checks":2})],cash,{},"ALL") is None
    path, = (tmp_path/"model-replay").glob("*.json")
    path.write_text(path.read_text().replace('"decisions":[]','"decisions":[{}]'))
    with pytest.raises(HTTPException):
        agent_model.saved(rows,cash,{},"ALL")


@pytest.mark.parametrize("side,sign",[("BUY",1),("SELL",-1)])
def test_directional_exhaustion_and_whipsaw_use_completed_candles(side,sign):
    s,p = sample()
    p.update(impulse=45,typical_range=50)
    s["bars"][16][4] = 10000-22*sign
    s["bars"][19][4] = 10000+22*sign
    facts,targets = agent_model.evidence(s,19,side,"m15_m1",p,1000)
    assert facts["whipsaw"] and facts["exhaustion"] and facts["move_pct_of_typical_5m"] == 90
    assert (facts["quick_hits"],facts["range_hits"]) == (1,0)
    assert targets == {"QUICK":17,"RANGE":36}
    s["bars"][16][4] += sign
    p["impulse"] -= 1
    facts,_ = agent_model.evidence(s,19,side,"m15_m1",p,1000)
    assert not facts["exhaustion"] and not facts["whipsaw"]
    s["bars"].pop(3)
    with pytest.raises(HTTPException):
        agent_model.evidence(s,19,side,"m15_m1",p,1000)


def test_cash_range_requires_forecast_or_repeated_support_and_validates_the_model_choice():
    s = session([10015]*60)
    p = dict(estimate=10,minimum_net=3,expected_net=6,gross_target=13,typical_range=25,
             impulse=15,support=["M15","H1","D1"],clearance=10)
    facts,targets = agent_model.evidence(s,59,"BUY","m15_m1",p,1)
    assert targets == {"QUICK":13} and "whipsaw" not in facts and facts["quick_hits"] == 4
    def handle(req):
        assert json.loads(req.content)["format"]["properties"]["action"]["enum"] == ["SKIP","QUICK"]
        return httpx.Response(200,json={"done":True,"message":{"content":'{"action":"RANGE","reason":"invalid"}'}})
    with httpx.Client(transport=httpx.MockTransport(handle)) as http, pytest.raises(HTTPException):
        agent_model.infer(http,"ollama","fake",facts,allow_range=False)
    for j in (14,29,44):
        s["bars"][j][4] = 10026
    facts,targets = agent_model.evidence(s,59,"BUY","m15_m1",p,1)
    assert facts["range_hits"] == 3 and targets["RANGE"] == 26


def test_cash_reach_distinguishes_a_late_recovery_from_a_fill_before_the_stop():
    s = session([10000]*61)
    p = dict(estimate=10,minimum_net=3,expected_net=6,gross_target=13,typical_range=25,
             impulse=15,support=["M15","H1","D1"],clearance=10)
    for j in (0,15,30):
        s["bars"][j][4] = 9990
    s["bars"][32][4] = 10020
    s["bars"][59][4] = 10015
    facts,targets = agent_model.evidence(s,59,"BUY","m15_m1",p,1)
    assert (facts["quick_hits"],facts["quick_before_stop"],facts["stop_before_quick"]) == (2,1,3)
    assert facts["last_bar_drove_move"] and facts["fragile_entry"] and "RANGE" not in targets
    s["bars"][60][4] = 99999
    assert agent_model.evidence(s,59,"BUY","m15_m1",p,1)[0] == facts


@pytest.mark.parametrize("elapsed,side,capped",[(6,"BUY",True),(15,"BUY",True),(16,"BUY",False),(6,"SELL",False)])
def test_recent_decline_is_directional_bounded_and_does_not_start_cooldown(monkeypatch,elapsed,side,capped):
    monkeypatch.setenv("TRADEFORGE_OLLAMA_MODEL","gemma3:4b")
    actions=iter(["SKIP","RANGE"])
    monkeypatch.setattr(agent_model,"infer",lambda *_,**kw:dict(action=next(actions),reason="Test"))
    s,p = sample()
    first = 20*MINUTE
    second = first+elapsed*MINUTE
    s["bars"] = session([10000]*(20+elapsed)+[10030,9984,10000,10000,10000],"FX")["bars"]
    s["bars"][21+elapsed][1] = 10030
    p.update(estimate=12,minimum_net=12,expected_net=21,gross_target=46)
    result=dict(signals=[],decisions=[],rejected=Counter(),reward_checks=[],overlapping=0,cooling=0,horizon=5)
    batches={first:[("m15_m1",s,19,"BUY",p.copy(),result,{})],
             second:[("m15_m1",s,19+elapsed,side,p.copy(),result,{})]}
    agent_entries._resolve(batches,dict(capital=1000000,quantity=1000,override=None),targeted=True,
                           decide=agent_model.decision_engine(None,"ollama"))
    assert result["cooling"] == 0 and len(result["decisions"]) == 2
    verdict=result["decisions"][1]
    assert verdict["target"] == (24 if capped else 46)
    assert verdict["review"].get("declined_at") == (first if capped else None)
    if capped:
        event, = result["signals"]
        assert (event["exit_reason"],event["held"],event["closing"]) == ("target",1,10030)


def test_independent_model_selection_and_scope(monkeypatch,tmp_path):
    monkeypatch.setattr(agent_model.config,"MARKET_DIR",tmp_path)
    monkeypatch.setenv("TRADEFORGE_OLLAMA_MODEL","fallback")
    monkeypatch.setenv("TRADEFORGE_INDIA_OLLAMA_MODEL","india:test")
    monkeypatch.setenv("TRADEFORGE_FX_OLLAMA_MODEL","fx:test")
    india=agent_model.policy("BSE")
    assert india is agent_model.policy("NSE")
    fx=agent_model.policy("FX")
    assert agent_model._name("ollama",india) == "india:test"
    assert agent_model._name("ollama",fx) == "fx:test"
    monkeypatch.delenv("TRADEFORGE_FX_OLLAMA_MODEL")
    assert agent_model._name("ollama",fx) == "fallback"
    assert agent_model._name("ollama",india) == "india:test"
    monkeypatch.setenv("TRADEFORGE_INDIA_OLLAMA_MODEL","ab:cloud")
    assert not agent_model._name("ollama",india)
    for scope in ("INDIA","NSE","BSE","FX"):
        kwargs=dict(rows=[{"id":"x","model":{}}],cash={"quantity":1},forex={"quantity":1000},scope=scope)
        saved=agent_model.save(**kwargs,provider="ollama")
        kwargs["cash" if scope=="FX" else "forex"]["quantity"] *= 2
        assert agent_model.saved(**kwargs) == saved
        kwargs["forex" if scope=="FX" else "cash"]["quantity"] *= 2
        assert agent_model.saved(**kwargs) is None


def test_india_sector_edge_in_cost_units_is_size_aware_and_market_specific():
    s=session([10015]*60)
    p=dict(estimate=10,minimum_net=5,expected_net=7,gross_target=15,typical_range=16,
           impulse=15,support=["M15","H1","D1"],clearance=9,rvol=1.5,excess_bps=2)
    facts,_=agent_model.evidence(s,59,"BUY","m15_m1",p,1)
    assert facts["thin_breakout"] and facts["sector_edge_costs"]==0.2
    assert "room_in_costs" not in facts and "whipsaw" not in facts
    p["excess_bps"]=15
    assert not agent_model.evidence(s,59,"BUY","m15_m1",p,1)[0]["thin_breakout"]


def test_fx_room_compares_directional_move_with_costs_without_sector_inputs():
    s,p=sample()
    p.update(typical_range=35,clearance=14)
    facts,_=agent_model.evidence(s,19,"BUY","m15_m1",p,1000)
    assert facts["limited_room"] and facts["room_in_costs"]==0.909
    assert "sector_edge_costs" not in facts and "relative_volume" not in facts
    p.update(typical_range=36)
    assert not agent_model.evidence(s,19,"BUY","m15_m1",p,1000)[0]["limited_room"]
    p.update(typical_range=35,clearance=17)
    assert not agent_model.evidence(s,19,"BUY","m15_m1",p,1000)[0]["limited_room"]
