"""Read-only lesson review and opt-in journal links."""
import pytest

from research_backend.app.crt_review import TOPICS, readiness


def test_review_covers_all_sources_and_duplicate_without_creating_signals(client):
    result=client.get("/api/three-candle-crt/examples")
    assert result.status_code==200
    items=result.json()["items"]
    pdf=[i for i in items if "source" in i]
    assert len(pdf)==93
    assert {i["source"] for i in pdf}=={f"HW-{i}.pdf" for i in range(4,26)}
    assert sum(int(i["last_page"])-int(i["first_page"])+1 for i in pdf)==209
    assert {i["source"] for i in pdf if i["duplicate"]}=={"HW-8.pdf"}
    assert {i["related_word_rules"] for i in items if "source" not in i}==set(TOPICS)
    assert all("signal" not in i for i in items)
    row=pdf[0]
    entry=client.post("/api/journal",json=dict(kind="CHART",title=row["label"],content=row["context"],
                                               tags=["mytreade","W08"]))
    assert entry.status_code==201,entry.text
    assert entry.json()["signal_reference"] is None


@pytest.mark.parametrize("symbol", ["BTCUSDT","MNQ","XAUUSD","JPYEUR"])
def test_unverified_execution_instruments_remain_review_only(client,symbol):
    assert not readiness(symbol).startswith("Replay supported")
    req=dict(symbol=symbol,start="2026-01-05",end="2026-01-06")
    for endpoint in ("sessions","backtest"):
        if endpoint=="backtest":
            req["frames"]="H4/M15"
        assert client.post("/api/three-candle-crt/"+endpoint,json=req).status_code==422


@pytest.mark.parametrize("symbol", ["EURUSD", "NZDUSD"])
def test_new_pairs_require_verified_execution_archive(client, symbol, monkeypatch, tmp_path):
    from research_backend.app import three_candle_backtest as replay
    monkeypatch.setattr(replay, "ARCHIVE", tmp_path / "midnight-history")
    req = dict(symbol=symbol, start="2021-12-18", end="2026-12-17", frames="D1/H1")
    response = client.post("/api/three-candle-crt/backtest", json=req)
    assert response.status_code == 422 and "No verified quote archive" in response.text


def test_preset_roundtrip_preserves_legacy_drawing(client):
    path="/api/drawings"
    params=dict(scope="MT5:GBPUSD:H4",shared=True)
    old=dict(id="1"*36,kind="fib",anchors=[dict(time=i,price=str(100+i)) for i in (1,2)],
             color="#111111",created_at=1,updated_at=1)
    new=dict(old,id="2"*36,fib_preset="retrace")
    result=client.post(path,params=params,json=dict(revision=0,items=[old,new]))
    assert result.status_code==200
    items=client.get(path,params=params).json()["items"]
    by_id={i["id"]:i for i in items}
    assert "fib_preset" not in by_id[old["id"]]
    assert by_id[new["id"]]["fib_preset"]=="retrace"
    assert by_id[new["id"]]["anchors"]==old["anchors"]
