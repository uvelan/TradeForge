import base64
import json
import pytest
from research_backend.app import db, storage
from test_mt5_recorded_cutoff import CLOSE, iso, png_bytes
from test_frozen_plan_exports import export

NATIVE=CLOSE+7200

@pytest.mark.parametrize("count,offset",[(10,0),(2010,0),(2010,5)])
def test_complete_selected_blind_lane(client,plan,count,offset):
    bars=[dict(time=NATIVE-600+i*60,open=1.1,high=1.11,low=1.09,close=1.1) for i in range(count)]
    part=storage.write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1","BID",bars)
    start=bars[offset]["time"];end=start+600
    r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",start=start,end=end,window_bars=5000))
    assert r.status_code==201,r.text
    replay=r.json()
    selected=bars[offset:offset+10]
    assert len(replay["market"]["candles"])==10 and len(replay["market"]["replay_cutoffs"])==10
    s=client.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
        cutoff=end-7200,chart_cutoff_native=end,clock_replay_session_id=replay["id"],
        decision_replay=dict(session_id=replay["id"],position=9,view="primary",time=selected[-1]["time"]),
        replay_lanes=["primary"],png=base64.b64encode(png_bytes()).decode()))
    assert s.status_code==201,s.text
    sid=s.json()["id"]
    t=client.post("/api/trades",json=plan|dict(timeframe="M1",snapshot_id=sid,knowledge_cutoff_utc=iso(end-7200))).json()
    uid=t["id"]
    assert client.post("/api/ai/exports/"+uid).status_code==201
    assert client.post("/api/trades/"+uid+"/decline",json=dict(reason="Review frozen selected bars")).is_success
    url="/api/learning/reviews/"+uid+"/1"
    opened=client.get(url)
    assert opened.status_code==200,opened.text
    prompt=opened.json()
    returned=prompt["prompt"]["lanes"][0]["bars"]
    print("SELECTED",count,offset,replay["id"],part["id"],[b["time"] for b in selected],"RETURNED",[b["time"] for b in returned])
    assert [b["time"] for b in returned]==[b["time"] for b in selected]
    assert all({k:b[k] for k in ("time","open","high","low","close")}==v for b,v in zip(returned,selected))
    assert client.get(url).json()["prompt_hash"]==prompt["prompt_hash"]
    early=client.post("/api/trades",json=plan|dict(timeframe="M1",snapshot_id=sid,
        knowledge_cutoff_utc=iso(start-7200))).json()["id"]
    assert client.post("/api/trades/"+early+"/decline",json=dict(reason="Earlier decision cutoff")).is_success
    early_prompt=client.get("/api/learning/reviews/"+early+"/1")
    assert early_prompt.status_code==200,early_prompt.text
    assert early_prompt.json()["prompt"]["lanes"][0]["bars"]==[]
    # A previously seen hash cannot authorize a new assessment after loss of source evidence.
    path=storage.MARKET_DIR/part["relative_path"]
    original=path.read_bytes()
    path.unlink()
    assert client.get(url).status_code==409
    path.write_bytes(b"damaged fixture")
    for _ in range(2):
        bad=client.post(url+"/assess",json=dict(prompt_hash=prompt["prompt_hash"],assessment="Assess selected bars"))
        assert bad.status_code==409,bad.text
    assert not db.rows("select * from decision_review_steps")
    path.write_bytes(original)
    result=client.post(url+"/assess",json=dict(prompt_hash=prompt["prompt_hash"],assessment="Assess selected bars"))
    assert result.status_code==200,result.text
    assert client.get(url).json()["prompt_hash"]==prompt["prompt_hash"]
    assert len(db.rows("select * from decision_review_steps"))==1


@pytest.mark.parametrize("companion",[False,True])
def test_terminal_position_preserves_companion_and_frozen_boundary(client,plan,companion):
    from test_mt5_recorded_cutoff import receipt
    bars=receipt()["capture"]["primary"]["bars"]
    storage.write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1","BID",bars)
    views=[]
    if companion:
        storage.write_partition("MT5","mt5-34f7bdfcb4b6","GBPUSD","candles","M1","BID",
            [dict(time=NATIVE,open=1.2,high=1.21,low=1.19,close=1.2)])
        views=[dict(view="comparison",symbol="GBPUSD",timeframe="M1")]
    r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
        start=NATIVE-600,end=NATIVE+60,window_bars=5000,views=views))
    assert r.status_code==201,r.text
    session=r.json()
    from hashlib import sha256
    raw=db.one("select payload from replay_sessions where id=?",(session["id"],))["payload"]
    assert sha256(raw.encode()).hexdigest()==session["id"] and "replay_cutoffs_utc" not in json.loads(raw)["market"]
    assert len(session["market"]["candles"])==10
    assert session["market"]["replay_cutoffs"][-2:]==[NATIVE,NATIVE+60]
    assert session["market"]["replay_cutoffs_utc"][-2:]==[CLOSE,CLOSE+60]
    s=client.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
        cutoff=CLOSE+60,chart_cutoff_native=NATIVE+60,clock_replay_session_id=session["id"],
        decision_replay=dict(session_id=session["id"],position=10,view="primary",time=bars[-1]["time"]),
        replay_lanes=["primary","comparison"] if companion else ["primary"],
        png=base64.b64encode(png_bytes()).decode()))
    assert s.status_code==201,s.text
    assert [len(l["bar_times"]) for l in s.json()["lanes"]]==([10,1] if companion else [10])
    package=export(client,plan,s.json()["id"],CLOSE+60)
    assert package.status_code==201,package.text
    print("POSITION_API",json.dumps(dict(session=session,snapshot=s.json(),export=package.json())))
