import json
from hashlib import sha256
import pytest
from research_backend.app import db
from test_mt5_recorded_cutoff import (CLOSE, KNOWN, REF, SNAP, iso, png_bytes, receipt, row, snapshot,
    datetime, UTC, lzma, struct, import_bi5, FEED, read_partition)
from test_frozen_plan_exports import export, rejected

def test_native_clock_pair(client, plan):
    row(receipt())
    native = CLOSE+7200
    assert client.post(SNAP,json=snapshot(CLOSE)|dict(chart_cutoff_native=native)).status_code==409
    spoof=client.post(SNAP,json=snapshot(native)|dict(chart_cutoff_native=native))
    print("SPOOF",spoof.status_code,spoof.text)
    if spoof.status_code==201:
        response=export(client,plan,spoof.json()["id"])
        print("BASELINE EXPORT",response.status_code,response.text)
    assert spoof.status_code==409
    accepted=client.post(SNAP,json=snapshot(KNOWN))
    assert accepted.status_code==201
    assert export(client,plan,accepted.json()["id"]).status_code==201

def test_stored_clock_pair(client, plan):
    row(receipt())
    meta=snapshot(CLOSE+7200);meta.pop("png")
    meta.update(chart_cutoff_native=CLOSE+7200,cutoff_domain="UTC",authority="USER_CHART_CAPTURE")
    raw=json.dumps(meta,sort_keys=True,separators=(",",":"));sid=sha256(raw.encode()+png_bytes()).hexdigest()
    with db.transaction() as cx:
        cx.execute("INSERT INTO chart_snapshots VALUES(?,?,?,?)",(sid,raw,png_bytes(),iso(KNOWN)))
    rejected(export(client,plan,sid))
    assert client.get(SNAP+"/"+sid+"/image").content==png_bytes()

@pytest.mark.parametrize("early",[True,False])
def test_paper_chart_only_plan_cutoff(client,plan,early):
    day=datetime.fromtimestamp(CLOSE,UTC)
    raw=lzma.compress(b"".join(struct.pack(">IIIff",ms,112004,112001,1,1)
        for ms in (1740001,1799999,1800000,1801500,1808000,1809000,1810000,1811000)))
    part=next(p for p in import_bi5(raw,"EURUSD",day.replace(hour=0,minute=0),10)["candle_datasets"]
        if p["price_basis"]=="BID" and p["timeframe"]=="M1")
    body=snapshot(KNOWN,None)|dict(source="DUKASCOPY_SAVED",lanes=[dict(symbol="EURUSD",timeframe="M1",
        role="primary",feed_id=FEED,price_basis="BID",partitions=[{k:part[k] for k in ("id","sha256")}],bars=[read_partition(part)[0]])])
    s=client.post(SNAP,json=body);assert s.status_code==201,s.text
    p=plan|dict(timeframe="M1",entry="1.12000",stop="1.11900",target="1.12200",snapshot_id=s.json()["id"],
        knowledge_cutoff_utc=iso(CLOSE-1 if early else KNOWN))
    t=client.post("/api/trades",json=p);assert t.status_code==201,t.text
    uid=t.json()["id"]
    e=client.post("/api/ai/exports/"+uid)
    assert e.status_code==(422 if early else 201),e.text
    data=dict(kind="ENTRY",sequence=1,version=1,quantity_eur=1000,decision_ms=KNOWN*1000)
    url="/api/paper/plans/"+uid+"/actions"
    a=client.post(url,json=data);b=client.post(url,json=data)
    print("PAPER",early,a.status_code,a.text)
    assert a.status_code==b.status_code==(409 if early else 200)
    if early:assert not db.rows("select * from plan_paper_events")
    else:
        assert a.json()["fill_id"]==b.json()["fill_id"]
        assert len(db.rows("select * from plan_paper_events"))==1


@pytest.mark.parametrize("feed",["mt5:MetaQuotes-Demo","mt5:undocumented"])
def test_unlinked_native_proof(client,plan,feed):
    e=receipt()
    for side in ("primary","comparison"):
        e["provenance"][side]["feed_id"]=feed
    row(e)
    r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",timeframe="M1",source="MT5",signal_reference=REF))
    assert r.status_code==201,r.text
    session=r.json()["id"]
    body=snapshot(CLOSE,None)|dict(chart_cutoff_native=CLOSE+7200,clock_replay_session_id=session)
    r=client.post(SNAP,json=body)
    if feed.endswith("undocumented"):
        assert r.status_code==409,r.text
    else:
        assert r.status_code==201,r.text
        sid=r.json()["id"]
        assert client.get(SNAP+"/"+sid).json()["cutoff"]==CLOSE
        assert export(client,plan,sid).status_code==201
        assert client.post(SNAP,json=body|dict(cutoff=CLOSE+7200)).status_code==409
