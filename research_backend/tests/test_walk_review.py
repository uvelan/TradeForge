"""Private forward protocol across supervised synthetic books."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import json
import sqlite3

from fastapi import HTTPException
import pytest

from test_paper_runtime import isolated,prepare,refresh
from research_backend.app import walk_review as review, walk_routes as api, candidate_trials as trials
from research_backend.app import db, study_evidence as store, shadow_review, paper_desk, paper_session, paper_ledger
from research_backend.app.markets import tape
from research_backend.app.markets.contracts import digest


def setup(monkeypatch):
    s = prepare(monkeypatch)
    assert refresh(s)[0]["status"]=="RESERVED"
    assert trials.advance(paper_desk.FX)==1
    s.tick()
    assert refresh(s)[0]["status"]=="OPEN"
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"]==1
    s.now+=330001
    assert shadow_review.advance()
    with db.transaction() as conn:
        (key,raw), = store.scan(conn,shadow_review.KIND)
        outcome = store.read(key,shadow_review.KIND,raw)
        trial = store.one(conn,trials.KIND,outcome["source"])
    return s,key,outcome,trial


def test_registration_excludes_backlog_and_is_idempotent(monkeypatch):
    s,key,row,trial = setup(monkeypatch)
    s.now+=86400000*10
    before = paper_ledger.audit(paper_desk.FX)
    assert not review.advance(lambda:True)
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _:review.advance(),range(2)))==1
    assert not review.advance()
    name = review._name(trial["sample"])
    with db.transaction() as conn:
        pin,plan,tail,last = review._open(conn,name)
        assert pin and not tail and not last and plan["registered_ms"]==s.now
        assert plan["challenger"]["version"].endswith("_MOVE") and plan["trials"]==13
        assert not review._enroll(plan,None,row)
        assert not review._enroll(plan,None,dict(row,decision_ms=s.now+1,session=plan["session"]))
        assert plan["terms"]==review._original(conn,trial)
        with pytest.raises(HTTPException):
            tape.read_report(conn,pin)
        store.point(conn,name,"")
        with pytest.raises(HTTPException):
            review._open(conn,name)
    assert paper_ledger.audit(paper_desk.FX)==before


def test_fixed_sampling_has_no_outcome_input():
    plan = dict(registered_ms=1,session="000",cap=review.CAP,sessions=review.SESSIONS,bucket_ms=1800000)
    last = None
    n = 0
    for day in range(1,151):
        for bin in range(13):
            row = dict(original="RESERVED",reservation="x",decision_ms=(day*48+bin)*1800000,
                       session=f"{day:03}")
            assert not review._enroll(plan,last,dict(row,original="BLOCKED"))
            step = review._enroll(plan,last,row)
            if bin==12:
                assert not step
                continue
            n+=1
            last = step
            assert not review._enroll(plan,last,dict(row,decision_ms=row["decision_ms"]+1))
    assert n==1800 and n<=review.walk.MAX_POINTS
    assert review._enroll(plan,last,dict(row,session="151",decision_ms=row["decision_ms"]+86400000))=="CLOSE"


def prior_plan(conn,trial,row):
    # Reuse one disposable settlement with a shorter test protocol to exercise the complete storage path.
    sample = trial["sample"]
    settings = paper_desk.settings(conn)
    from research_backend.app import walk_points
    pin = review._name(sample)
    at = row["decision_ms"]-86400000*5
    plan = dict(order_authority=False,promotion_authority=False,registered_ms=at,mode="FORWARD",
                session=review.paper_goals.session_id(sample["cut"]["item"],at),identity=row["identity"],
                account=row["account"],symbol=row["symbol"],venue=row["venue"],trials=13,
                terms=review._original(conn,trial),challenger=walk_points.challenger(trial),
                settings=review._settings(conn,settings),implementation=review.implementation(),
                signature=review.agent_points.signature(trial),sessions=1,cap=12,bucket_ms=1800000,
                policy=review.walk.policy())
    key = store.append(conn,review.REGISTER,at,plan)
    review._bind(conn,pin,at,key,None)
    return key,plan


def test_real_reservation_audit_seal_and_immutable_replay(monkeypatch):
    s,key,row,trial = setup(monkeypatch)
    name = review._name(trial["sample"])
    with db.transaction() as conn:
        pin,plan = prior_plan(conn,trial,row)
    assert review.advance()
    s.now+=86400000
    with db.transaction() as conn:
        _,_,tail,last = review._open(conn,name)
        assert last["source"]==key and last["count"]==1
        with pytest.raises(HTTPException):
            review._finish(conn,pin,plan,tail,None)
        monkeypatch.setattr(review,"SESSIONS",1)
        with pytest.raises(HTTPException):
            review._finish(conn,pin,dict(plan,trials=1),tail,None)
        doc = review._finish(conn,pin,plan,tail,None)
        assert doc["audit"]["actual"]==[291] and doc["report"]["submitted"]==1
        assert doc["report"]["verdict"]=="UNKNOWN"
        report = store.append(conn,review.KIND,s.now,doc)
        store.point(conn,review.KIND+pin,report)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    listing = api.history(request)
    assert listing["state"]=="OFF" and listing["items"][0]["id"]==report
    assert api.detail(report)["matched"] and api.detail(report)["report"]==doc["report"]
    with db.transaction() as conn:
        store.point(conn,review.STEP+pin,"f"*64)
        with pytest.raises(HTTPException):
            review._open(conn,name)
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            conn.execute("UPDATE desk_report SET payload='{}' WHERE id=?",(key,))
    original = store.one
    def missing(conn,kind,item):
        if item==key:
            return store.read(item,kind,"{}")
        return original(conn,kind,item)
    with monkeypatch.context() as mp:
        mp.setattr(store,"one",missing)
        with pytest.raises(HTTPException):
            api.detail(report)
    monkeypatch.setattr(review,"implementation",lambda:"0"*64)
    assert api.detail(report)["matched"] is None


def test_original_paper_terms_and_source_required(monkeypatch):
    s,key,row,trial = setup(monkeypatch)
    with db.transaction() as conn:
        before = review._original(conn,trial)
        kind = paper_session.PREFIX+row["account"]
        raw = conn.execute("SELECT payload FROM desk_report WHERE kind=? AND created=?",
                           (kind,row["decision_ms"])).fetchall()
        doc, = [json.loads(r[0]) for r in raw if json.loads(r[0])["receipt"]==trial["source"]]
        doc["config"]["goals"]["max_attempts"]+=1
        assert review._terms(doc["config"])!=before
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            conn.execute("UPDATE desk_report SET payload=? WHERE id=?",
                         (json.dumps(doc),digest([kind,doc["command"]])))
        with pytest.raises(HTTPException):
            review._original(conn,dict(trial,source="0"*64))
        with pytest.raises(HTTPException):
            review._original(conn,dict(trial,sample=dict(trial["sample"],reservation="0"*64)))
    with db.transaction() as conn:
        assert not store.policy(conn,review.CURSOR)


def test_route_examples_are_read_only():
    assert api.example()["report"]["verdict"]=="PASS" and api.example()["matched"]
    with pytest.raises(HTTPException):
        api.example("invalid")
    assert not db.rows("SELECT * FROM desk_report")


def test_forward_cursor_cannot_skip_a_reservation(monkeypatch):
    _,key,_,_ = setup(monkeypatch)
    with db.transaction() as conn:
        store.point(conn,review.CURSOR,key)
    with pytest.raises(HTTPException,match="Forward cursor changed"):
        review.advance()
