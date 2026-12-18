"""End-to-end causal cuts of synthetic stream evidence. No terminal access."""
from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, event_store
from research_backend.app.markets import feature_checks as checks, instrument_registry as registry
from research_backend.app.markets import providers, routes, stream_plan as plans, stream_store, tape

NOW = int(datetime(2026,2,3,5,tzinfo=UTC).timestamp()*1000)


def quote(item, at, price):
    return dict(identity=item["identity"],observed_ms=at,received_ms=at,ordinal=0,
                bid=price,ask=price+5,kind="QUOTE",source_id="a"*64)


@pytest.fixture
def case(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"test.sqlite3")
    db.initialize()
    ctx=SimpleNamespace(now=NOW)
    monkeypatch.setattr(providers,"now",lambda:ctx.now)
    monkeypatch.setattr(providers,"env",lambda *a:pytest.fail("No provider credentials needed"))
    items=[dict(venue="FX",symbol=symbol,provider="MT5",provider_symbol=symbol+".demo",
                tick_size=1,lot_size=100000,quantity_step=1000,settlement="FX_SPOT",
                permitted_use="PAPER",order_types=["MARKET"],publication_delay_ms=0,
                fx_schedule="NEW_YORK_17") for symbol in ("EURUSD","GBPUSD")]
    saved=registry.register(registry.Registration(day="2026-02-03",instruments=items))
    ctx.plan=plans.change(plans.Change(revision="0"*64,action="START",registry_id=saved["id"],consent=True))
    ctx.items=saved["instruments"]
    ctx.params=dict(revision=ctx.plan["revision"],primary=ctx.items[0]["identity"],
                    peers=[ctx.items[1]["identity"]],frame="M1",lookback=2)
    ctx.stream=ctx.plan["groups"][0]["stream_id"]
    ctx.now=NOW+122_001
    key=ctx.stream,"1"*32
    state=stream_store.claim(*key,max_rows=2)
    ctx.lease=(*key,state["generation"])
    rows=[quote(item,NOW+offset,100000+10*n+i) for n,offset in
          enumerate([1000,50000,61000,119000,122001]) for i,item in enumerate(ctx.items)]
    stream_store.append(*ctx.lease,expected_cursor=0,cursor=ctx.now,rows=rows)
    return ctx


def test_saved_readiness_survives_late_correction_and_stale_replay(case):
    app=FastAPI()
    app.include_router(routes.router)
    url="/api/markets/features"
    origin="http://127.0.0.1:4180"
    with TestClient(app,base_url=origin,client=("127.0.0.1",4000),headers={"Origin":origin}) as client:
        result=client.post(url+"/check",json=case.params)
        assert result.status_code==200,result.text
        assert "a"*64 not in result.text and "source_id" not in result.text
        saved=result.json()
        summary=saved["assessment"]
        assert summary["ready"] and not saved["order_authority"]
        assert summary["features"]["bid_sma"]==100020
        assert summary["bars"][-1]["bid"]["close"]==100030
        assert [leg["seq"] for leg in saved["legs"]]==[10,10]
        assert client.post(url+"/check",json=case.params).json()==saved
        assert len([r for r in event_store.page()["items"] if r["key"]==saved["id"]])==1
        # Correction arrives in a later publication at the same millisecond.
        changed=dict(quote(case.items[0],NOW+119000,100050),received_ms=case.now)
        stream_store.append(*case.lease,expected_cursor=case.now,cursor=case.now,rows=[changed])
        revised=client.post(url+"/check",json=case.params).json()
        assert revised["id"]!=saved["id"]
        assert revised["assessment"]["bars"][-1]["bid"]["close"]==100050
        assert client.get(url+"/"+saved["id"]).json()==saved
        case.now+=10001
        stale=client.post(url+"/check",json=case.params).json()["assessment"]
        assert not stale["ready"] and "STALE" in stale["reasons"] and "PEER_STALE" in stale["reasons"]
        assert stale["features"] is None
        with pytest.raises(HTTPException):
            tape.saved(saved["id"])
        assert client.post(url+"/check",json=case.params|dict(peers=[case.params["primary"]])).status_code==422
        assert client.post(url+"/check",json=case.params|dict(frame="H4",lookback=42)).status_code==422
        assert client.post(url+"/check",json=case.params,headers={"Origin":"https://example.org"}).status_code==403


def test_missing_peer_and_reconnected_generation_wait_for_evidence(case):
    missing=checks.review(checks.Request(**(case.params|dict(peers=["b"*64]))))
    assert "PEER_MISSING" in missing["assessment"]["reasons"] and not missing["assessment"]["ready"]
    stream_store.release(*case.lease)
    stream_store.claim(case.stream,"2"*32)
    status=checks.review(checks.Request(**case.params))["assessment"]
    assert "TRANSPORT_DEGRADED" in status["reasons"] and not status["ready"]
    plans.change(plans.Change(action="STOP",revision=case.plan["revision"]))
    with pytest.raises(HTTPException,match="Observation plan changed"):
        checks.review(checks.Request(**case.params))


def test_bad_cache_cannot_silently_reconstruct_eligibility(case):
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload='stale' WHERE key=?",("FEATURE_V1/"+case.stream,))
    status=checks.review(checks.Request(**case.params))["assessment"]
    assert not status["ready"] and "RECOVERY_REQUIRED" in status["reasons"]
    assert not db.rows("SELECT * FROM market_ticket")
