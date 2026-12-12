"""Public routes, disposable state and a controlled ten-bar receipt. No terminal."""
import base64
from datetime import UTC, datetime
import json
import lzma
from pathlib import Path
import struct
import pytest
from research_backend.app import db, indicator_routes
from research_backend.app.historical_import import FEED, import_bi5
from research_backend.app.storage import read_partition
from test_chart_snapshot_lanes import png_bytes
from research_backend.tests.test_mt5_time_domains import clock

FILE = Path(__file__).resolve().parents[2]/"docs/midnight-saved-strategy/mt5-time-review/independent/tradeforge-independent-legacy-61.json"
CLOSE = 1796812200
KNOWN = CLOSE+9
URL = "/api/indicators/signals"
SNAP = "/api/chart-snapshots"
REF = {"event_key":json.loads(FILE.read_bytes())["event_key"],"status":"SMT_CONFIRMED"}


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def receipt():
    return json.loads(FILE.read_bytes()) | {"observed_at_utc":KNOWN}


def row(e):
    with db.transaction() as cx:
        cx.execute("INSERT INTO smt_event_history VALUES (?,?,?,?,?)",
                   (e["event_key"],"fixture",e["status"],e["transitions"][-1]["time"],json.dumps(e)))


def snapshot(t, ref=REF):
    return dict(symbol="EURUSD",source="MT5",timeframe="M1",cutoff=t,
                signal_reference=ref,png=base64.b64encode(png_bytes()).decode())


def test_delayed_public_capture(client,monkeypatch):
    original=receipt()
    def fetch(symbol,tf,limit,*,provenance,last_open,**kw):
        provenance.update(feed_id="mt5:MetaQuotes-Demo",price_basis="BID")
        side="primary" if symbol=="EURUSD" else "comparison"
        return [bar for bar in original["capture"][side]["bars"] if bar["time"]<=last_open]
    monkeypatch.setattr(indicator_routes,"mt5_live_feed_id",lambda:"mt5:MetaQuotes-Demo")
    monkeypatch.setattr(indicator_routes,"mt5_rates",fetch)
    def poll(t):
        monkeypatch.setattr(indicator_routes,"datetime",clock(t))
        r=client.post("/api/indicators/smt/live",json=dict(primary_symbol="EURUSD",comparison_symbol="GBPUSD",
            timeframe="M1",period=2,alignment_bars=0,available_through=t+7200,alert_after=CLOSE-120))
        assert r.is_success,r.text
        return r.json()
    poll(CLOSE-40)
    assert poll(KNOWN)["alerts"][0]["event_key"]==REF["event_key"]
    def status(**params):
        return [(r["status"],r.get("knowledge_available_at_utc")) for r in client.get(URL,params=params).json()["items"]]
    assert [s for s,_ in status(start=CLOSE,end=CLOSE+1)]==["SMT_CONFIRMED"]
    for t in [CLOSE+1,KNOWN-1]:
        assert [s for s,_ in status(as_of=t)]==["SMT_CANDIDATE"]
    for t in [KNOWN,KNOWN+1]:
        assert status(as_of=t)==[("SMT_CONFIRMED",KNOWN)]
    original["capture"]["primary"]["bars"][0]["high"]+=.1
    poll(KNOWN+90)
    assert status(as_of=KNOWN+89)==[("SMT_CONFIRMED",KNOWN)]
    assert status(as_of=KNOWN+90)==[("SMT_SOURCE_CORRECTED",KNOWN+90)]


@pytest.mark.parametrize("observed,published,expected",[(True,None,KNOWN),(False,None,None),(True,KNOWN+20,KNOWN+20)])
def test_legacy_asof(client,observed,published,expected):
    e=json.loads(FILE.read_bytes())
    if not observed:e.pop("alert_recorded_at")
    if published:e["watch_published_at"]=published
    for side in ("primary","comparison"):e["provenance"][side]["feed_id"]="mt5:undocumented"
    row(e)
    get=lambda t:client.get(URL,params=dict(as_of=t)).json()["items"]
    assert not get((expected or KNOWN+300)-1)
    if expected:
        item,=get(expected)
        assert item["confirmed_at_utc"] is None and item["knowledge_available_at_utc"]==expected


def test_snapshot(client):
    row(receipt())
    assert client.post(SNAP,json=snapshot(CLOSE+1)).status_code==409
    assert db.rows("select id from chart_snapshots")==[]
    response=client.post(SNAP,json=snapshot(CLOSE+60))
    assert response.status_code==201,response.text
    sid=response.json()["id"]
    read=client.get(SNAP+"/"+sid).json()
    assert read["signal_transition_at"]==CLOSE+7200 and read["signal_transition_at_utc"]==CLOSE
    assert read["signal_knowledge_available_at_utc"]==KNOWN
    assert client.get(SNAP+"/"+sid+"/image").content==png_bytes()


def test_replay_clock(client):
    row(receipt())
    replay=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5",timeframe="M1",signal_reference=REF))
    assert replay.status_code==201,replay.text
    session=replay.json()
    for pane in (session["market"],session["views"]["comparison"]):
        assert len(pane["candles"])==10
        for b in pane["candles"]:
            assert b.get("session_utc_open")==b["time"]-7200
    assert session["signal_knowledge_available_at_utc"]==KNOWN


@pytest.mark.parametrize("t,damaged",[(CLOSE+1,None),(KNOWN,None),(KNOWN,"missing"),(KNOWN,"corrupt")])
def test_review(client,plan,t,damaged):
    e=receipt()
    if damaged=="missing":e.pop("capture")
    if damaged=="corrupt":e["capture"]["comparison"]["bars"][1]["close"]-=1
    row(e)
    trade=client.post("/api/trades",json=plan|dict(timeframe="M1",signal_reference=REF,knowledge_cutoff_utc=iso(t))).json()
    uid=trade["id"]
    assert client.post(f"/api/trades/{uid}/decline",json={"reason":"Independent practice"}).is_success
    url=f"/api/learning/reviews/{uid}/1"
    result=client.get(url)
    if damaged:
        assert result.status_code==409 and "capture" in result.text.lower(),result.text
        return
    assert result.is_success,result.text
    prompt=result.json()["prompt"]
    if t<KNOWN:
        assert prompt["lanes"]==[] and prompt["signal_reference"] is None
        return
    assert prompt["cutoff"]==KNOWN
    for side,lane in zip(("primary","comparison"),prompt["lanes"],strict=True):
        assert lane["capture_sha256"]==e["capture"][side]["sha256"]
        assert lane["revision_available_at_utc"]==KNOWN and lane["bars"]==e["capture"][side]["bars"]
    digest=result.json()["prompt_hash"]
    assert client.post(url+"/assess",json=dict(prompt_hash=digest,assessment="Evaluate only the recorded lanes")).is_success
    assert client.get(url).json()["prompt_hash"]==digest


@pytest.mark.parametrize("delay",[1,8,9,10])
def test_package_and_paper(client,plan,delay):
    row(receipt())
    t=CLOSE+delay
    day=datetime.fromtimestamp(CLOSE,UTC)
    raw=lzma.compress(b"".join(struct.pack(">IIIff",ms,112004,112001,1,1)
             for ms in (1740001,1799999,1800000,1801500,1808000,1809000,1810000,1811000)))
    part=next(p for p in import_bi5(raw,"EURUSD",day.replace(hour=0,minute=0),10)["candle_datasets"]
              if p["price_basis"]=="BID" and p["timeframe"]=="M1")
    bar=read_partition(part)[0]
    snap=client.post(SNAP,json=snapshot(t,None)|dict(source="DUKASCOPY_SAVED",
        lanes=[dict(symbol="EURUSD",timeframe="M1",role="primary",feed_id=FEED,price_basis="BID",
                    partitions=[{k:part[k] for k in ("id","sha256")}],bars=[bar])]))
    assert snap.status_code==201,snap.text
    trade=client.post("/api/trades",json=plan|dict(timeframe="M1",entry="1.12000",stop="1.11900",target="1.12200",
                    snapshot_id=snap.json()["id"],signal_reference=REF,knowledge_cutoff_utc=iso(t))).json()
    uid=trade["id"]
    package=client.post("/api/ai/exports/"+uid)
    action=client.post("/api/paper/plans/"+uid+"/actions",json=dict(kind="ENTRY",sequence=1,version=1,quantity_eur=1000,decision_ms=t*1000))
    print("BOUNDARY",delay,package.status_code,action.status_code,action.text[:100],len(db.rows("select * from plan_paper_events")))
    if t<KNOWN:
        assert package.status_code==422 and action.status_code==409 and "signal" in action.text.lower()
        assert not db.rows("select * from plan_paper_events") and not db.rows("select * from ai_packages")
    else:
        assert package.status_code==201,package.text
        assert action.is_success,action.text
        assert len(db.rows("select * from plan_paper_events"))==1


def test_legacy_alert_only_attests_its_confirmation(client):
    e=receipt()
    old=dict(e)
    for k in ("alert_recorded_at","observed_at_utc"):old.pop(k)
    row(old)
    with db.transaction() as cx:
        cx.execute("insert into smt_alerts values (?,?,?,?)",(e["event_key"],"fixture",e["confirmed_at"],json.dumps(e)))
    invalid=dict(old,status="SMT_INVALIDATED",transitions=[*old["transitions"],dict(status="SMT_INVALIDATED",time=old["confirmed_at"]+60)])
    row(invalid)
    assert client.get(URL,params={"as_of":KNOWN-1}).json()["items"]==[]
    item,=client.get(URL,params={"as_of":KNOWN+200}).json()["items"]
    assert item["status"]=="SMT_CONFIRMED" and item["knowledge_available_at_utc"]==KNOWN
    assert client.get(URL+"/"+REF["event_key"],params=dict(status="SMT_INVALIDATED")).json()["knowledge_available_at_utc"] is None


def test_unknown_broker_and_correction_snapshot(client):
    e=receipt()
    for s in ("primary","comparison"):e["provenance"][s]["feed_id"]="mt5:unknown"
    row(e)
    assert client.post(SNAP,json=snapshot(KNOWN-1)).status_code==409
    snap=client.post(SNAP,json=snapshot(KNOWN))
    assert snap.status_code==201
    read=client.get(SNAP+"/"+snap.json()["id"]).json()
    assert read["signal_transition_at_utc"] is None and read["signal_knowledge_available_at_utc"]==KNOWN
    fixed=KNOWN+90
    corr=dict(e,status="SMT_SOURCE_CORRECTED",source_correction=dict(previous_status=e["status"],observed_at=fixed,changes=[]),
        transitions=[*e["transitions"],dict(status="SMT_SOURCE_CORRECTED",time=fixed)])
    with db.transaction() as cx:
        cx.execute("insert into smt_source_corrections values (?,?,?,?)",(e["event_key"],"fixture",fixed,json.dumps(corr)))
    ref=REF|dict(status=corr["status"])
    assert client.post(SNAP,json=snapshot(fixed-1,ref)).status_code==409
    accepted=client.post(SNAP,json=snapshot(fixed,ref)).json()
    metadata=client.get(SNAP+"/"+accepted["id"]).json()
    assert metadata["signal_transition_at_utc"]==metadata["signal_knowledge_available_at_utc"]==fixed


def test_old_snapshot_preserves_bytes(client):
    from hashlib import sha256
    row(receipt())
    meta=snapshot(CLOSE+7260);meta.pop("png")
    meta.update(signal_transition_at=CLOSE+7200,chart_context="FROZEN",authority="USER_CHART_CAPTURE")
    raw=json.dumps(meta,sort_keys=True,separators=(",",":"));png=png_bytes()
    sid=sha256(raw.encode()+png).hexdigest()
    with db.transaction() as cx:
        cx.execute("insert into chart_snapshots values (?,?,?,?)",(sid,raw,png,iso(KNOWN)))
    reopened=client.get(SNAP+"/"+sid).json()
    assert reopened["id"]==sid and reopened["cutoff_domain"]=="LEGACY_UNVERIFIED"
    assert reopened["signal_transition_at_utc"]==CLOSE and client.get(SNAP+"/"+sid+"/image").content==png
    assert db.one("select metadata from chart_snapshots where id=?",(sid,))["metadata"]==raw
