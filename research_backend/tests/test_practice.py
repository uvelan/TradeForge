"""Journal simulations never cross into paper state, capture or policy updates."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, method_catalog, practice, practice_cases
from research_backend.app.markets import providers

ROOT = "/methods/practice"


@pytest.fixture
def desk(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"test.db")
    db.initialize()
    monkeypatch.setattr(providers,"now",lambda:1704137400000)
    for key in ("client","read","env"):
        monkeypatch.setattr(providers,key,lambda *_:pytest.fail("Provider access"))
    app = FastAPI()
    app.include_router(method_catalog.router)
    with TestClient(app) as client:
        yield client
    for table in ("market_ticket","market_ticket_event","market_capture","market_quote","desk_forward","desk_policy"):
        assert not db.rows("SELECT * FROM "+table)
    assert not db.rows("SELECT id FROM desk_report WHERE kind NOT LIKE 'LEARNER_V1/%'")


def answers(case="fx", variant="B"):
    first = practice.sample(case,variant,0)
    step = first["decision_step"]
    frame = practice_cases.frame(case,variant,step,True)
    incorrect = next(item for item in frame["choices"] if item!=frame["answer"])
    return dict(command_id="f"*32,case=case,variant=variant,step=step,choice=incorrect,
                revision=frame["revision"],confidence=75,reasoning="Private test",tags=["Price side"])


@pytest.mark.parametrize("case",["fx","india","investment","agent"])
def test_hidden_future_and_archived_rewind(case,desk,monkeypatch):
    req = answers(case)
    path = ROOT+f"/frame?case={case}&variant=B&step="
    assert desk.get(path+"0&blind=false").status_code==409
    first = desk.get(path+"0").json()
    cut = desk.get(path+str(first["count"]-1)).json()
    assert cut["step"]==first["decision_step"]
    assert "answer" not in cut and "explanation" not in cut
    assert not any(b["at_ms"]>cut["at_ms"] for b in cut["bars"]+cut["peer"])
    response = desk.post(ROOT+"/submit",json=req)
    assert response.status_code==200 and response.headers["Cache-Control"]=="no-store"
    result = response.json()
    assert result["next_review"]=="2024-01-03"
    assert result["response"]["choice"]!=result["frame"]["answer"]
    assert "lesson" not in result
    monkeypatch.setattr(practice_cases,"frame",lambda *_a,**_k:pytest.fail("Reading current example"))
    assert desk.post(ROOT+"/submit",json=req).json()==result
    path = ROOT+"/history/"+result["id"]+"?step="
    rewind = desk.get(path+"0").json()
    assert rewind["frame"]==first and "response" not in rewind and "lesson" not in rewind
    last = desk.get(path+str(first["count"]-1)).json()
    assert last["lesson"]["revision"]==result["lesson_revision"]
    assert desk.get(path+"98").status_code==404


def test_parallel_retry_retake_and_history_integrity(desk):
    req = practice.Response(**answers())
    with ThreadPoolExecutor(2) as workers:
        a,b = workers.map(practice.submit,[req,req])
    assert a==b
    with pytest.raises(HTTPException):
        practice.submit(req.model_copy(update={"choice":"NEW"}))
    c = practice.submit(req.model_copy(update={"command_id":"e"*32}))
    assert a["id"]!=c["id"]
    assert [row["id"] for row in practice.history()["items"]]==[c["id"],a["id"]]
    assert practice.history(before=c["id"])["items"][0]["id"]==a["id"]
    with pytest.raises(sqlite3.IntegrityError,match="immutable"), db.transaction() as conn:
        conn.execute("UPDATE desk_report SET payload='{}' WHERE id=?",(a["id"],))
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",("b"*64,practice.ATTEMPTS+"bad",123,"{}"))
    assert desk.get(ROOT+"/history/"+"b"*64+"?step=1").status_code==409


def test_invalid_submissions_and_observation_are_read_only(desk):
    req = answers()
    for edit in (dict(order_authority=True),dict(choice="Private text"),dict(step=0),
                 dict(variant="A"),dict(confidence=True),dict(revision="a"*64),dict(next_review="2025-02-29")):
        response = desk.post(ROOT+"/submit",json=req|edit)
        assert response.status_code in (409,422)
        assert "Private" not in response.text
    assert desk.get(ROOT+"/history").json()["items"]==[]
    assert desk.post(ROOT+"/observe",json={"action":"BUY"}).status_code==405
    page = desk.get(ROOT+"/observe?method=indicator.fair_value_gap").json()
    assert page["projection"] is None and page["order_authority"] is False
    assert not db.rows("SELECT * FROM desk_report")


def test_observe_only_then_paper_then_replay(tmp_path,monkeypatch):
    from scripts.paper_example import Example
    from test_paper_runtime import change, POLICY
    from research_backend.app import paper_runtime
    monkeypatch.setattr(db,"DATABASE",tmp_path/"bridge.db")
    db.initialize()
    for name in ("client","env","read"):
        monkeypatch.setattr(providers,name,lambda *_:pytest.fail("Provider access"))
    s = Example(("AUDUSD","NSE"))
    monkeypatch.setattr(providers,"now",lambda:s.now)
    s.setup()
    s.warm()
    def evidence():
        return [len(db.rows("SELECT * FROM "+table)) for table in (
            "desk_report","market_ticket","market_capture","desk_policy","desk_forward","market_quote")]
    before = evidence()
    fx = "indicator.fair_value_gap"
    for symbol,method,size in (("AUDUSD",fx,3),("NSE","cash.signal.trend",7)):
        row = practice.observe(method,s.ids[symbol])
        assert row["mode"]=="OBSERVATION" and row["receipt"] is None
        projection = row["projection"]
        assert len(projection["bars"])==size and projection["conditions"][0]["state"]=="PASSED"
    assert evidence()==before
    change("ENABLE",s,policy=POLICY)
    paper_runtime.tick({stream:("1"*32,gen) for stream,(gen,_) in s.books.items()})
    before = evidence()
    paper = practice.observe(fx,s.ids["AUDUSD"])
    assert paper["mode"]=="PAPER" and paper["receipt"] and paper["projection"]["zone"]
    assert evidence()==before
    s.tick()
    before = evidence()
    prior = practice.observe(fx,s.ids["AUDUSD"],paper["receipt"])
    assert prior["projection"]["view"]=="REPLAY"
    assert prior["projection"]["at_ms"]==paper["projection"]["decision_ms"]<s.now
    assert prior["projection"]["bars"]==paper["projection"]["bars"]
    assert evidence()==before
