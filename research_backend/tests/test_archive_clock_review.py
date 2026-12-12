import json
from hashlib import sha256
from test_mt5_recorded_cutoff import CLOSE, KNOWN, REF, receipt, row, snapshot, iso, png_bytes
from test_frozen_plan_exports import export
from research_backend.app import db
from research_backend.app.storage import write_partition

def test_saved_clock_projection(client):
    e=receipt()
    part=write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1",e["provenance"]["primary"]["price_basis"],e["capture"]["primary"]["bars"])
    r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",timeframe="M1",source="MT5_SAVED"))
    assert r.status_code==201,r.text
    replay=r.json()
    b=replay["market"]["candles"][-1]
    assert b["time"]==CLOSE+7200-60
    assert b.get("session_utc_open")==CLOSE-60

def test_bad_legacy_blind_prompt(client,plan):
    row(receipt())
    meta=snapshot(CLOSE+7200);meta.pop("png")
    meta.update(chart_cutoff_native=CLOSE+7200,cutoff_domain="UTC",authority="USER_CHART_CAPTURE")
    raw=json.dumps(meta,sort_keys=True,separators=(",",":"));sid=sha256(raw.encode()+png_bytes()).hexdigest()
    with db.transaction() as cx:
        cx.execute("INSERT INTO chart_snapshots VALUES(?,?,?,?)",(sid,raw,png_bytes(),iso(KNOWN)))
    t=client.post("/api/trades",json=plan|dict(timeframe="M1",snapshot_id=sid)).json()
    uid=t["id"]
    assert client.post("/api/ai/exports/"+uid).status_code==422
    assert client.post("/api/trades/"+uid+"/decline",json={"reason":"Independent blind review"}).is_success
    url="/api/learning/reviews/"+uid+"/1"
    opened=client.get(url)
    print("BLIND",opened.status_code,opened.text)
    if opened.is_success:
        a=client.post(url+"/assess",json=dict(prompt_hash=opened.json()["prompt_hash"],assessment="Evaluate only the original evidence"))
        print("ASSESS",a.status_code,a.text)
    assert opened.status_code==409
    for _ in range(2):
        assert client.post(url+"/assess",json=dict(prompt_hash="0"*64,assessment="Evaluate only recorded evidence")).status_code==409
    assert not db.rows("select * from decision_review_steps")
    assert client.get("/api/chart-snapshots/"+sid+"/image").content==png_bytes()


def test_old_pinned_snapshot_clock_is_derived_without_rewrite(client,plan):
    import base64
    e=receipt()
    part=write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1","BID",e["capture"]["primary"]["bars"])
    lane=dict(role="primary",symbol="EURUSD",timeframe="M1",feed_id="mt5-34f7bdfcb4b6",price_basis="BID",
              partitions=[{k:part[k] for k in ("id","sha256")}],bars=e["capture"]["primary"]["bars"])
    s=client.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
        cutoff=CLOSE+7200,png=base64.b64encode(png_bytes()).decode(),lanes=[lane]))
    assert s.status_code==201,s.text
    sid=s.json()["id"]
    raw=db.one("select metadata from chart_snapshots where id=?",(sid,))["metadata"]
    read=client.get("/api/chart-snapshots/"+sid).json()
    assert read["cutoff"]==CLOSE and read["chart_cutoff_native"]==CLOSE+7200
    t=client.post("/api/trades",json=plan|dict(timeframe="M1",snapshot_id=sid,knowledge_cutoff_utc=iso(CLOSE))).json()
    assert client.post("/api/ai/exports/"+t["id"]).status_code==201
    assert client.post("/api/trades/"+t["id"]+"/decline",json={"reason":"Review valid frozen capture"}).is_success
    url="/api/learning/reviews/"+t["id"]+"/1"
    prompt=client.get(url)
    assert prompt.status_code==200,prompt.text
    assert len(prompt.json()["prompt"]["lanes"][0]["bars"])==10
    assert client.post(url+"/assess",json=dict(prompt_hash=prompt.json()["prompt_hash"],assessment="Independent recorded review")).status_code==200
    assert db.one("select metadata from chart_snapshots where id=?",(sid,))["metadata"]==raw
