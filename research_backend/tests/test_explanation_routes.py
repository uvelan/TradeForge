import json
from fastapi import HTTPException
import pytest

from test_paper_runtime import isolated,prepare,refresh
from research_backend.app import agent_rank, candidate_trials, paper_desk, db
from research_backend.app.explanation_routes import explain
from scripts import benchmark_agent_explanations as bench

PIN = "1"*64


def test_local_projection_is_rebuilt_without_model_or_writes(monkeypatch):
    state = prepare(monkeypatch,("EURUSD","AUDUSD"))
    refresh(state)
    assert candidate_trials.advance(paper_desk.FX)==2 and agent_rank.advance()
    item, = agent_rank.history()["items"]
    rows = db.rows("SELECT id FROM desk_report ORDER BY id")
    monkeypatch.setattr(bench,"local",lambda *_:pytest.fail("model access"))
    proof = explain(key=item["id"])
    assert proof["mode"]=="SHADOW" and proof==explain(key=item["id"])
    assert proof["claims"] and not proof["order_authority"] and not proof["promotion_authority"]
    assert explain(case="INDIA")["mode"]=="SYNTHETIC"
    assert db.rows("SELECT id FROM desk_report ORDER BY id")==rows
    monkeypatch.setattr(agent_rank,"implementation",lambda: "f"*64)
    with pytest.raises(HTTPException) as error:
        explain(key=item["id"])
    assert error.value.status_code==409


@pytest.mark.parametrize("args", [{},{"case":"PRIVATE"},{"case":"INDIA","key":PIN}])
def test_only_one_verified_source(args):
    with pytest.raises(HTTPException):
        explain(**args)


def test_no_endpoint_or_prompt_override():
    for port,path in [(80,"/api/tags"),(19023,"/api/pull"),("https://invalid","/api/tags")]:
        with pytest.raises(ValueError):
            bench.local(port,path)
    with pytest.raises(ValueError):
        bench.task("custom",0)


def runtime(monkeypatch,allocation=1048576):
    monkeypatch.setattr(bench,"video",lambda:None)
    def fake(port,path,body=None):
        if body:
            assert body["stream"] is False and body["model"]==bench.MODEL
            i = fake.step
            fake.step+=1
            goal = bench.task(bench.CASES[i],i)[1]
            answer = json.dumps(dict(claim_id=goal["id"],citation=goal["citations"][0]))
            raw = [answer,'{"citation":"extra",'+answer[1:],
                   json.dumps(dict(claim_id=goal["id"],citation=PIN)),"null",answer][i]
            return dict(model=bench.MODEL,response=raw,done=i!=4,done_reason="stop")
        return {"models":[dict(name=bench.MODEL,digest=PIN,size_vram=allocation,
                details=dict(quantization_level="Q4_K_M",parameter_size="7.6B"))]}
    fake.step=0
    monkeypatch.setattr(bench,"local",fake)


def test_schema_is_distinct_from_evidence_and_digest_required(monkeypatch):
    runtime(monkeypatch)
    with pytest.raises(ValueError):
        bench.benchmark(19023,"2"*64)
    result = bench.benchmark(19023,PIN)
    assert result["schema_valid"]==2 and result["grounded"]==1
    assert not result["enabled"] and not result["order_authority"]


@pytest.mark.parametrize("allocation",[None,True,0,float("inf"),2**50])
def test_missing_measurement_aborts(monkeypatch,allocation):
    runtime(monkeypatch,allocation)
    with pytest.raises(ValueError):
        bench.benchmark(19023,PIN)


def test_timeout_has_no_public_details(monkeypatch,capsys):
    def timeout(*_):
        raise TimeoutError("do not disclose")
    monkeypatch.setattr(bench,"local",timeout)
    monkeypatch.setattr("sys.argv",["study","--digest",PIN])
    assert bench.main()==1
    output = capsys.readouterr().out
    assert "do not disclose" not in output and json.loads(output)["enabled"] is False
