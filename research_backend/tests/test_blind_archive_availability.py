import base64
import json
import pytest
from datetime import datetime,UTC
from research_backend.app import db,storage
from test_mt5_recorded_cutoff import receipt, CLOSE, iso, png_bytes

@pytest.mark.parametrize("summer,delay,unverified",[(False,True,False),(True,True,False),(False,False,False),(False,True,True)])
def test_blind_respects_archive_availability(client,plan,summer,delay,unverified):
    native=CLOSE+7200
    utc=CLOSE
    if summer:
        utc=int(datetime(2026,6,11,10,30,tzinfo=UTC).timestamp())
        native=utc+10800
    feed="mt5-undocumented" if unverified else "mt5-34f7bdfcb4b6"
    original=receipt()["capture"]["primary"]["bars"]
    shift=native-(CLOSE+7200)
    bars=[dict(b,time=b["time"]+shift,available_at=b["time"]+shift+60) for b in original]
    if delay:bars[-1]["available_at"]=native+60
    else:
        for b in bars:b.pop("available_at")
    part=storage.write_partition("MT5",feed,"EURUSD","candles","M1","BID",bars)
    end=native+(60 if delay else 0)
    r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
        start=native-600,end=end,window_bars=5000))
    assert r.status_code==201,r.text
    replay=r.json()
    req=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",cutoff=utc+(60 if delay else 0),
        chart_cutoff_native=end,clock_replay_session_id=replay["id"],
        decision_replay=dict(session_id=replay["id"],position=9,view="primary",time=bars[-1]["time"]),
        replay_lanes=["primary"],png=base64.b64encode(png_bytes()).decode())
    saved=client.post("/api/chart-snapshots",json=req)
    if unverified:
        assert saved.status_code==409,saved.text
        assert not db.rows("select * from chart_snapshots")
        return
    assert saved.status_code==201,saved.text
    sid=saved.json()["id"]
    meta=client.get("/api/chart-snapshots/"+sid).json()
    records=[]
    for bound in ([utc,utc+59,utc+60] if delay else [utc]):
        p=client.post("/api/trades",json=plan|dict(snapshot_id=sid,timeframe="M1",knowledge_cutoff_utc=iso(bound)))
        assert p.status_code==201,p.text
        tid=p.json()["id"]
        assert client.post("/api/trades/"+tid+"/decline",json=dict(reason="Controlled delayed candle")).is_success
        url="/api/learning/reviews/"+tid+"/1"
        opened=client.get(url);assert opened.status_code==200,opened.text
        prompt=opened.json()
        assessed=client.post(url+"/assess",json=dict(prompt_hash=prompt["prompt_hash"],assessment="Evaluate available bars only"))
        assert assessed.status_code==200,assessed.text
        assert client.get(url).json()["prompt_hash"]==prompt["prompt_hash"]
        records.append(dict(trade_id=tid,cutoff=bound,prompt=prompt,assessed=assessed.json()))
    print("DELAYED_API",json.dumps(dict(summer=summer,delay=delay,partition=part,replay=replay["id"],snapshot=meta,records=records)))
    assert meta["lanes"][0]["latest_bar_available_at"]==utc+(60 if delay else 0)
    for item in records:
        expected=bars[:-1] if delay and item["cutoff"]<utc+60 else bars
        actual=item["prompt"]["prompt"]["lanes"][0]["bars"]
        assert [b["time"] for b in actual]==[b["time"] for b in expected]
        assert actual[-1]["available_at"]==(utc+60 if delay and len(actual)==10 else utc if not delay else utc-60)
        stored=item["assessed"]["prompt"]
        assert stored==item["prompt"]["prompt"]
    assert len(db.rows("select * from decision_review_steps"))==len(records)
