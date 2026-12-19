"""Frozen research projections over disposable paper accounts."""
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
import pytest

from test_paper_runtime import isolated, prepare, refresh
from research_backend.app import candidate_trials as trials, candidate_inputs, db, paper_desk, paper_runtime
from research_backend.app.markets import tape


def test_demo_no_effect_or_peer_vote():
    for market in ("FX","INDIA"):
        a = trials.example(market)
        b = trials.example(market,False)
        assert a==trials.example(market) and a["mode"]=="SYNTHETIC" and not a["order_authority"]
        assert a["result"]["trials"][0]["status"]=="SIGNAL"
        assert b["result"]["context"]["peer"]=="PEER_MISSING"
        assert not trials.history()["items"]
    assert not db.rows("SELECT * FROM desk_report")


def test_research_replays_the_paper_cut_and_keeps_duplicates_grouped(monkeypatch):
    s = prepare(monkeypatch,("AUDUSD","EURUSD","NSE","BSE"))
    refresh(s)
    before = paper_runtime.snapshot("TEST")
    with ThreadPoolExecutor(2) as workers:
        assert sum(workers.map(trials.advance,[paper_desk.FX]*2))==2
    assert trials.advance(paper_desk.CASH)==2
    assert paper_runtime.snapshot("TEST")==before
    assert trials.advance(paper_desk.CASH)==trials.advance(paper_desk.FX)==0
    items = trials.history()["items"]
    assert len(items)==4
    assert len({r["parent"] for r in items})==3
    cash = [r for r in items if r["market"]=="INDIA"]
    assert all(trials.replay(r["id"])["peer"] is None for r in cash)
    assert any(trials.replay(r["id"])["reason"]=="ISSUER_LOCK" for r in cash)
    s.tick()
    refresh(s)
    assert trials.advance(paper_desk.FX)==0
    for row in items:
        detail = trials.replay(row["id"])
        assert detail["matched"] and detail["result"]["context"]["at_ms"]==row["at_ms"]<s.now
        assert len(detail["result"]["trials"])==13
        with db.transaction() as conn,pytest.raises(HTTPException):
            tape.read_report(conn,row["id"])
    monkeypatch.setattr(trials,"implementation",lambda:"0"*64)
    assert trials.replay(items[0]["id"])["matched"] is None


def test_stopped_reader_leaves_work_unconsumed_and_never_writes_an_order(monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    assert trials.advance(paper_desk.FX,lambda:True)==0
    assert not trials.history()["items"]
    assert trials.advance(paper_desk.FX)==1
    assert len(trials.history()["items"])==1


def test_unavailable_study_preserves_ledger_and_exposes_gap(monkeypatch):
    s = prepare(monkeypatch)
    def unavailable(*a):
        raise ValueError("PRIVATE")
    monkeypatch.setattr(candidate_inputs,"sample",unavailable)
    assert refresh(s)[0]["status"]=="RESERVED"
    s.tick()
    assert refresh(s)[0]["status"]=="OPEN"
    trials.advance(paper_desk.FX)
    assert trials.history()["incomplete"] and not trials.history()["items"]
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"]==1


def test_one_pool_failure_does_not_starve_other_pool(monkeypatch):
    import asyncio
    observed = []
    def read(name,stopping):
        observed.append(name)
        if name==paper_desk.FX:
            raise ValueError("PRIVATE")
        return 2
    monkeypatch.setattr(trials,"advance",read)
    worker = trials.Worker()
    asyncio.run(worker.once(asyncio.Event()))
    assert observed==[paper_desk.FX,paper_desk.CASH]
    assert worker.health=={paper_desk.FX:"CHECK_EVIDENCE",paper_desk.CASH:"RECORDED"}


def test_transient_quote_change_cannot_seal_a_false_miss(monkeypatch):
    from research_backend.app.evaluation_pool import Pool
    s = prepare(monkeypatch)
    class Changed:
        def evaluate(self,tasks,timeout_ms):
            pool = Pool()
            try:
                result = pool.evaluate(tasks,timeout_ms)
                s.tick()
                return result
            finally:
                pool.close()
    paper_runtime.tick(s.owners,Changed())
    assert trials.advance(paper_desk.FX)==0
    assert refresh(s)[0]["status"]=="RESERVED"
    assert trials.advance(paper_desk.FX)==1
    only, = trials.history()["items"]
    assert only["status"]=="RESERVED"
    with db.transaction() as conn:
        saved = trials.evidence.one(conn,trials.KIND,only["id"])
        assert saved["sample"]["reservation"] and saved["sample"]["evaluation"]
