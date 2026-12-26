"""Repeat controlled delayed-archive assessments and verify persisted prompts after API restart."""
from pathlib import Path
import argparse,contextlib,importlib.util,io,json,subprocess,sys,tempfile
from types import SimpleNamespace

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=Path.cwd()
    sys.path[:0]=[str(root),str(root/"research_backend/tests")]
    spec=importlib.util.spec_from_file_location("availability_conftest",root/"research_backend/tests/conftest.py")
    fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
    import pytest
    from fastapi.testclient import TestClient
    from test_blind_archive_availability import test_blind_respects_archive_availability
    from research_backend.app import db
    from research_backend.app.main import app
    from test_mt5_recorded_cutoff import CLOSE,iso
    receipt={"revision":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"cases":[]}
    for summer,delay in [(False,True),(True,True),(False,False)]:
        with tempfile.TemporaryDirectory(prefix="availability-proof-") as tmp,pytest.MonkeyPatch.context() as mp:
            fixture=fixtures.client.__wrapped__(Path(tmp),mp,SimpleNamespace(fixturenames=()))
            client=next(fixture)
            try:
                out=io.StringIO()
                with contextlib.redirect_stdout(out):
                    test_blind_respects_archive_availability(client,fixtures.plan.__wrapped__(),summer,delay,False)
                result=json.loads(next(l[len("DELAYED_API "):] for l in out.getvalue().splitlines() if l.startswith("DELAYED_API ")))
                last=result["records"][-1]["trade_id"]
                plan=client.get("/api/trades/"+last).json()["versions"][0]["plan"]
                cutoff=result["records"][0]["cutoff"]
                fresh=client.post("/api/trades",json=plan|dict(knowledge_cutoff_utc=iso(cutoff))).json()["id"]
                assert client.post("/api/trades/"+fresh+"/decline",json={"reason":"Fresh review after restart"}).is_success
                before=db.rows("select * from decision_review_steps order by trade_id,step")
                try:next(fixture)
                except StopIteration:pass
                with TestClient(app, base_url="http://127.0.0.1") as restarted:
                    fresh_read=restarted.get("/api/learning/reviews/"+fresh+"/1")
                    assert fresh_read.status_code==200,fresh_read.text
                    assert len(fresh_read.json()["prompt"]["lanes"][0]["bars"])==(9 if delay else 10)
                    for item in result["records"]:
                        read=restarted.get("/api/learning/reviews/"+item["trade_id"]+"/1")
                        assert read.status_code==200 and read.json()["prompt_hash"]==item["prompt"]["prompt_hash"]
                    assert db.rows("select * from decision_review_steps order by trade_id,step")==before
                    result["fresh_after_restart"]=fresh_read.json()
                    result["immutable_steps_after_restart"]=before
                receipt["cases"].append(result)
            finally:
                try:next(fixture)
                except StopIteration:pass
    args.output.write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf8")
    print(args.output)

if __name__=="__main__":main()
