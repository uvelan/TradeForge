"""Public endpoint receipt for the frozen partition selection regression."""
import argparse
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import json
import base64

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("checkout",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--baseline",action="store_true")
    args=parser.parse_args()
    root=args.checkout.resolve()
    sys.path[:0]=[str(root),str(root/"research_backend/tests")]
    import pytest
    import importlib.util
    spec=importlib.util.spec_from_file_location("range_conftest",root/"research_backend/tests/conftest.py")
    conftest=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)
    from research_backend.app import db,storage
    from test_mt5_recorded_cutoff import CLOSE,iso,png_bytes
    import subprocess
    results={"revision":subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip(),"cases":[]}
    for count,offset in [(10,0),(2010,0),(2010,5)]:
        with tempfile.TemporaryDirectory(prefix="range-review-probe-") as tmp, pytest.MonkeyPatch.context() as mp:
            fixture=conftest.client.__wrapped__(Path(tmp),mp,SimpleNamespace(fixturenames=()))
            client=next(fixture)
            try:
                native=CLOSE+7200
                bars=[dict(time=native-600+i*60,open=1.1,high=1.11,low=1.09,close=1.1) for i in range(count)]
                part=storage.write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1","BID",bars)
                selected=bars[offset:offset+10];end=selected[-1]["time"]+60
                r=client.post("/api/replay/sessions",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
                    start=selected[0]["time"],end=end,window_bars=5000))
                assert r.status_code==201,r.text
                session=r.json()
                snap=client.post("/api/chart-snapshots",json=dict(symbol="EURUSD",source="MT5_SAVED",timeframe="M1",
                    cutoff=end-7200,chart_cutoff_native=end,clock_replay_session_id=session["id"],
                    decision_replay=dict(session_id=session["id"],position=9,view="primary",time=selected[-1]["time"]),
                    replay_lanes=["primary"],png=base64.b64encode(png_bytes()).decode()))
                assert snap.status_code==201,snap.text
                plan=conftest.plan.__wrapped__()|dict(timeframe="M1",snapshot_id=snap.json()["id"],knowledge_cutoff_utc=iso(end-7200))
                trade=client.post("/api/trades",json=plan);assert trade.status_code==201,trade.text
                uid=trade.json()["id"]
                package=client.post("/api/ai/exports/"+uid);assert package.status_code==201,package.text
                assert client.post("/api/trades/"+uid+"/decline",json=dict(reason="Record selected review evidence")).is_success
                url="/api/learning/reviews/"+uid+"/1"
                opened=client.get(url);assert opened.status_code==200,opened.text
                prompt=opened.json()
                assessed=client.post(url+"/assess",json=dict(prompt_hash=prompt["prompt_hash"],assessment="Assess the frozen selected bars"))
                assert assessed.status_code==200,assessed.text
                returned=prompt["prompt"]["lanes"][0]["bars"]
                assert len(returned)==(max(0,offset) if args.baseline and count==2010 else 10)
                try:next(fixture)
                except StopIteration:pass
                from fastapi.testclient import TestClient
                from research_backend.app.main import app
                with TestClient(app, base_url="http://127.0.0.1") as restarted:
                    readback=restarted.get(url)
                    assert readback.status_code==200,readback.text
                    assert readback.json()["prompt_hash"]==prompt["prompt_hash"]
                results["cases"].append(dict(restart_prompt_hash=readback.json()["prompt_hash"],rows=count,offset=offset,partition=part,session=session["id"],
                    positions=len(session["market"]["replay_cutoffs"]),selected=selected,snapshot=snap.json(),
                    plan=trade.json(),export_status=package.status_code,review_status=opened.status_code,
                    prompt=prompt,assessment=assessed.json(),review_steps=len(db.rows("select * from decision_review_steps"))))
            finally:
                try:next(fixture)
                except StopIteration:pass
    args.output.write_text(json.dumps(results,indent=2)+"\n",encoding="utf8")
    print(args.output)

if __name__=="__main__":main()
