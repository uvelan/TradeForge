"""Causal regime classification, veto-only selection and incremental control learning."""
from copy import deepcopy
from datetime import date,timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from research_backend.app import midnight_regime as regime
from research_backend.app.midnight_market import Bar, stamp
from research_backend.tests.test_midnight_adaptive import CFG, DAY, DECISION, example
from scripts.midnight_regime import rebuild


def bars(end,delta=1,span=4,volume=4):
    result={}
    for i in range(60):
        t=end-3600+i*60
        o=1000+i*delta
        result[t]=Bar(t,o,o+span,o-span,o+delta,volume)
    return result


class Market:
    symbol="AUDUSD"
    def load(self,day):
        assert day<DAY and day.weekday()<5
        return None,bars(stamp(day)+DECISION-stamp(DAY))


@pytest.mark.parametrize("delta,width,count,expected",[
    (1,4,4,"trending"),(-1,4,4,"trending"),(0,4,4,"ranging"),(1,10,4,"volatile"),(1,10,1,"low_liquidity")])
def test_regime_is_cutoff_bound(delta,width,count,expected):
    m=bars(DECISION,delta,width,count)
    q=np.array([[DECISION*1000,100,102]])
    result=regime.classify(Market(),DAY,DECISION,m,q,CFG)
    assert result["name"]==expected and result["sessions"]==20
    m[DECISION]=Bar(DECISION,0,100000,0,99999,99999)
    future=np.array([[DECISION*1000,100,102],[DECISION*1000+1,100,500]])
    assert result==regime.classify(Market(),DAY,DECISION,m,future,CFG)
    del m[DECISION-60]
    assert regime.classify(Market(),DAY,DECISION,m,q,CFG)["name"]=="unknown"


def session(day,net=-1,when=None):
    ctrl=dict(state="closed",net_r=net,resolved=when or stamp(day,5),reason="STOP",filled=True,placed=True)
    skipped=dict(state="rejected",net_r=None,reason="LOW_LIQUIDITY",placed=False,filled=False)
    return dict(day=str(day),run="demo",symbol="AUDUSD",complete=True,cases=[
        dict(case="test",pattern="retest",environment={"name":"trending"},decision=stamp(day,3),
             control=ctrl,regime=skipped)])


def test_causal_memory_uses_skipped_control_excludes_late_and_duplicate_days():
    mem=regime.Memory("demo","AUDUSD",str(DAY-timedelta(days=9)))
    for n in range(10,0,-1):
        r=session(DAY-timedelta(days=n),when=stamp(DAY) if n==1 else None)
        if n==10:
            r["cases"]*=2
        mem.observe(r)
    evidence=mem.evidence(DAY,"trending","retest")
    assert evidence["days"]==8 and evidence["closed"]==9 and evidence["adverse"]
    assert mem.evidence(DAY,"ranging","retest")["closed"]==0
    assert mem.evidence(DAY,"trending","range_reversal")["closed"]==0
    with pytest.raises(ValueError,match="Nonchronological"):
        mem.observe(r)
    with pytest.raises(ValueError,match="overlaps"):
        mem.evidence(DAY-timedelta(days=1),"trending","retest")
    with pytest.raises(ValueError,match="Different"):
        mem.observe(dict(session(DAY),run="other"))


def test_rebuild_cannot_see_today_or_future():
    rows=[session(DAY+timedelta(days=i)) for i in range(-7,3)]
    memory=rebuild(rows,"demo","AUDUSD",DAY)
    assert not memory.evidence(DAY,"trending","retest")["adverse"]
    assert rebuild(rows,"demo","AUDUSD",DAY+timedelta(days=1)).evidence(
        DAY+timedelta(days=1),"trending","retest")["adverse"]


def test_existing_vetoes_cannot_be_rescued_and_plan_remains_immutable():
    q=np.array([[DECISION*1000,100,102]])
    normal=bars(DECISION)
    memory=regime.Memory("demo","AUDUSD","")
    for params in ({"calendar":None},{"late_spread":19},{"volume":60},{"breach":True}):
        blocked=example(**params)
        result,=regime.apply_regime([deepcopy(blocked)],Market(),DAY,normal,q,CFG,memory)
        assert result["events"]==blocked["events"] and result["gates"]==blocked["gates"]
    c=example()
    for m,reason in (({}, "INSUFFICIENT_REGIME_HISTORY"),(bars(DECISION,volume=1),"LOW_LIQUIDITY")):
        res,=regime.apply_regime([deepcopy(c)],Market(),DAY,m,q,CFG,memory)
        assert res["events"][-1]["reason"]==reason and res["plan"]==c["plan"]
    for i in range(8,0,-1):
        memory.observe(session(DAY-timedelta(days=i)))
    res,=regime.apply_regime([deepcopy(c)],Market(),DAY,normal,q,CFG,memory)
    assert res["events"][-1]["reason"]=="ADVERSE_REGIME_HISTORY"
    assert res["plan"]==c["plan"]


def test_forward_summary_is_separate_and_read_only(client,monkeypatch):
    from research_backend.app import midnight_regime_api as api
    rows=[session(DAY)]
    monkeypatch.setattr(api,"study",lambda _: (rows,[],DAY+timedelta(days=1),"chain"))
    url="/api/midnight-regime/performance?broker=exness&symbol=AUDUSD"
    response=client.get(url).json()
    assert response["control"]["closed"]==1 and response["regime"]["closed"]==0
    assert response["regime"]["win_pct"] is None
    assert client.get(url+"&scope=prospective").json()["sessions"]==0
    assert client.post("/api/midnight-regime/AUDUSD/2024-01-09/adaptive",json={}).status_code==405
    assert client.get("/api/midnight-regime/performance?broker=other&symbol=AUDUSD").status_code==422


def test_consume_verified_next_day_once_for_both_pairs(tmp_path,monkeypatch):
    import json
    from scripts import midnight_regime as runner
    from contextlib import nullcontext
    day=date(2024,1,10)
    root=tmp_path/"study"
    source=tmp_path/"source"
    broker="brokers-mt5"
    doc=dict(registered="2024-01-09T03:30:00+00:00",first_session=str(day),
             feeds={broker:{"end":"2024-01-09"}},pairs=["AUDUSD","GBPUSD"])
    target=source/"prospective"/broker
    target.mkdir(parents=True)
    (source/"registration.json").write_text(json.dumps(doc))
    capture=source/"captures"/broker/"a"/"ticks"
    capture.mkdir(parents=True)
    parts=[dict(symbol=s,day=str(day),sha256="hash") for s in doc["pairs"]]
    manifest=capture/"manifest.json"
    manifest.write_text(json.dumps(dict(feed="mt5:MetaQuotes-Demo",partitions=parts)))
    _,chain=runner.next_day(target,doc)
    ref=dict(day=str(day),broker=broker,quotes=runner.digest(manifest),previous=chain,calendar="events",
             sessions=[dict(day=str(day),symbol=s,partition="hash",execution=[]) for s in doc["pairs"]])
    (target/(str(day)+".json")).write_text(json.dumps(ref))
    monkeypatch.setattr(runner,"checked",lambda *a:(doc,{"id":"demo"},None))
    monkeypatch.setattr(runner,"read_study",lambda *a:([],[],*runner.next_day(root/"prospective"/broker,doc)))
    monkeypatch.setattr(runner,"load_calendar",lambda p:SimpleNamespace(digest="events"))
    q=np.array([[stamp(day)*1000,100,101],[(stamp(day,5)+61)*1000,100,101]])
    monkeypatch.setattr(runner.Market,"_load",lambda *a:(q,{}))
    monkeypatch.setattr(runner,"history",lambda *a:[])
    monkeypatch.setattr(runner,"model_before",lambda *a:None)
    monkeypatch.setattr(runner.db,"transaction",nullcontext)
    monkeypatch.setattr(runner,"replay",lambda market,*a:(dict(session(day),symbol=market.symbol),[]))
    assert runner.advance(root,broker,source)=="scored"
    assert runner.advance(root,broker,source)=="awaiting verified capture"
    result=json.loads((root/"prospective"/broker/(str(day)+".json")).read_bytes())
    assert [r["symbol"] for r in result["sessions"]]==doc["pairs"]
