from copy import deepcopy
from research_backend.app.midnight_cohort import evidence
from research_backend.app.midnight_neighbours import Sample
from datetime import timedelta
from hashlib import sha256
import json

import pytest

from research_backend.app import midnight_forward as policy
from research_backend.app.midnight_market import Bar, stamp
from research_backend.tests.test_midnight_adaptive import DAY, DECISION, example
from scripts.midnight_prospective import next_day


def test_range_is_known_before_impulse():
    bars=[Bar(i*180,100,104,96,100,8) for i in range(12)]
    bars[9]=Bar(1620,100,109,96,102,8)
    bars[10]=Bar(1800,102,103,87,89,20)
    bars[11]=Bar(1980,89,90,86,87,8)
    swing,broken,anchor,extreme,level=policy.box_break(bars,"short",5)
    assert swing["known"]==broken.t and extreme==109 and level==104
    assert anchor.t<broken.t
    bars[9]=Bar(1620,100,104,96,102,8)
    assert policy.box_break(bars,"short",5) is None


def test_evening_context_requires_contiguous_bars_and_unbroken_gap():
    minutes={}
    for i,p in enumerate([110,104,100,100]):
        for j in range(15):
            t=stamp(DAY)-3600+900*i+j*60
            minutes[t]=Bar(t,p,p+2,p-2,p,1)
    zone,=policy.evening(minutes,DAY)
    assert zone["known"]==stamp(DAY)-900 and zone["side"]=="short"
    t=stamp(DAY)-60
    minutes[t]=Bar(t,100,115,99,115,1)
    assert policy.evening(minutes,DAY)==[]
    del minutes[t]
    assert policy.evening(minutes,DAY)==[]


def test_held_break_is_directional_and_excludes_next_minute():
    c=dict(branch="long",decision=DECISION,swing={"price":100},mss={"bar":{"o":98,"c":108}})
    m={t:Bar(t,100,106,99,103,1) for t in range(DECISION-180,DECISION,60)}
    assert policy.held_break(c,m)
    m[DECISION]=Bar(DECISION,103,105,50,52,1)
    assert policy.held_break(c,m)
    m[DECISION-60]=Bar(DECISION-60,100,106,99,102,1)
    assert not policy.held_break(c,m)
    assert policy.held_break(dict(c,branch="short",swing={"price":105}),m)
    del m[DECISION-60]
    assert not policy.held_break(c,m)


@pytest.mark.parametrize("kwargs",[{"calendar":None},{"volume":60},{"late_spread":19},{"breach":True}])
def test_challenger_preserves_all_rejections(monkeypatch,kwargs):
    c=example(**kwargs)
    monkeypatch.setattr(policy,"candidates",lambda *args:[])
    from research_backend.app.midnight_quality import Quality
    args=("AUDUSD",DAY,{},None,None,{}, {},DECISION,None)
    assert policy.challenge([deepcopy(c)],args,[],Quality())==[c]


def test_forward_date_cannot_be_reused_or_backdated(tmp_path):
    doc=dict(registered="2026-12-17T02:00:00+00:00",first_session="2026-12-17",
             feeds={"mt":{"end":"2026-12-16"}})
    first,chain=next_day(tmp_path,doc)
    assert str(first)=="2026-12-17"
    path=tmp_path/"2026-12-17.json"
    path.write_text(json.dumps(dict(day=str(first),previous=chain)))
    assert next_day(tmp_path,doc)==(first+timedelta(days=1),sha256(path.read_bytes()).hexdigest())
    path.write_text(json.dumps(dict(day=str(first),previous="changed")))
    with pytest.raises(ValueError,match="chain"):
        next_day(tmp_path,doc)
    with pytest.raises(ValueError,match="Overlapping"):
        next_day(tmp_path,dict(doc,first_session="2026-12-16"))


def test_challenger_read_only(client):
    path="/api/midnight/AUDUSD/2024-01-09/"
    assert client.get(path+"strict?policy=forward").status_code==422
    assert client.post(path+"adaptive?policy=forward",json={"kind":"paper","at":DECISION,"case":"a"*20}).status_code==422

def test_spread_evidence_ignores_duplicates_later_outcomes_and_other_costs():
    def sample(i,spread=0.2,end=0):
        return Sample(str(DAY-timedelta(days=i)),end,(0,0,0,0,0,spread),"closed",-1)
    c={"plan":{"spread_risk":0.05}}
    prior=[sample(i) for i in range(1,8)]
    prior.extend([sample(2),sample(0),sample(9,0.8),sample(10,end=stamp(DAY))])
    assert evidence(prior,DAY,c)["sessions"]==7
    assert not evidence(prior,DAY,c)["veto"]
    assert evidence([*prior,sample(11)],DAY,c)["veto"]


def test_completed_forward_session_is_append_only(monkeypatch,tmp_path):
    from scripts import midnight_prospective as runner
    from types import SimpleNamespace
    from datetime import date
    import numpy as np
    day=date(2024,1,10)
    broker="brokers-mt5"
    doc=dict(registered="2024-01-09T03:30:00+00:00",first_session=str(day),
             feeds={broker:{"end":"2024-01-09"}},pairs=["AUDUSD","GBPUSD"])
    parts=[dict(symbol=s,day=str(day-timedelta(days=i)),sha256="abc")
           for i in range(33) for s in doc["pairs"]]
    (tmp_path/"manifest.json").write_text(json.dumps(dict(feed="mt5:MetaQuotes-Demo",
        broker_clock="Europe/Helsinki",basis="bid/ask integer 1e-5",partitions=parts)))
    monkeypatch.setattr(runner,"checked",lambda *a:(doc,{"id":"test"},None))
    monkeypatch.setattr(runner,"load_calendar",lambda p:SimpleNamespace(digest="calendar"))
    monkeypatch.setattr(runner,"history",lambda *a:[])
    monkeypatch.setattr(runner,"model_before",lambda *a:None)
    monkeypatch.setattr(runner,"compare",lambda s,d,*args:dict(symbol=s,day=str(d)))
    from contextlib import nullcontext
    monkeypatch.setattr(runner.db,"transaction",nullcontext)
    q=np.array([[stamp(day)*1000,100,101],[(stamp(day,5)+61)*1000,100,101]])
    monkeypatch.setattr(runner,"session_for",lambda *a:(q,{},None))
    runner.evaluate(tmp_path,broker,tmp_path,tmp_path)
    file=tmp_path/"prospective"/broker/(str(day)+".json")
    entry=json.loads(file.read_bytes())
    assert [s["symbol"] for s in entry["sessions"]]==doc["pairs"]
    assert next_day(file.parent,doc)[0]==day+timedelta(days=1)


def test_collection_cannot_run_before_post_close(monkeypatch,tmp_path):
    from scripts import midnight_forward_capture as capture
    monkeypatch.setattr(capture.time,"time",lambda:stamp(DAY,5))
    registration=dict(first_session=str(DAY),code=capture.code_hash())
    (tmp_path/"registration.json").write_text(json.dumps(registration))
    monkeypatch.setattr(capture,"acquire",lambda *args:pytest.fail("premature capture"))
    capture.collect(tmp_path,DAY)
    assert not (tmp_path/"captures").exists()
    with pytest.raises(ValueError,match="first registered"):
        capture.collect(tmp_path,DAY-timedelta(days=1))
    registration["code"]="changed"
    (tmp_path/"registration.json").write_text(json.dumps(registration))
    with pytest.raises(ValueError,match="Unregistered"):
        capture.collect(tmp_path,DAY)
