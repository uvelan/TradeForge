"""End-to-end opportunity history with a fenced synthetic recorder."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from test_paper_runtime import isolated, prepare, refresh
from research_backend.app import candidate_trials, db, event_store, paper_desk, paper_ledger, shadow_review as review
from research_backend.app.markets import tape


def test_shared_example_has_distinct_causal_outcomes():
    samples = [review.example(case) for case in
               ("MISSED_WINNER","AVOIDED_LOSS","FILL_FAILURE","UNKNOWN","BREAKEVEN")]
    assert [r["status"] for r in samples]==["MISSED_WINNER","AVOIDED_LOSS","FILL_FAILURE","UNKNOWN","BREAKEVEN"]
    assert len({r["parent"] for r in samples})==1
    assert [r["outcome"]["net"] for r in samples]==[290,-110,None,None,0]
    assert all(not r["order_authority"] and r["mode"]=="SYNTHETIC" for r in samples)
    assert not db.rows("SELECT * FROM desk_report")


def test_review_after_deadline_never_counts_a_paper_win_as_missed(monkeypatch):
    s = prepare(monkeypatch)
    assert refresh(s)[0]["status"]=="RESERVED"
    assert candidate_trials.advance(paper_desk.FX)==1
    assert not review.advance()
    s.tick()
    assert refresh(s)[0]["status"]=="OPEN"
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"]==1
    assert not review.advance()
    s.now+=330001
    before = paper_ledger.audit(paper_desk.FX)
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _:review.advance(),range(2)))==1
    only, = review.history()["items"]
    result = review.detail(only["id"])
    assert result["status"]=="SHADOW_WIN" and result["observations"]==2
    assert result["actual"]["status"]=="WIN" and result["actual"]["net_minor"]==291
    assert result["actual"]["fees_minor"]==8
    assert len(result["actual"]["fills"])==2
    assert result["outcome"]["mae"]>=5 and result["outcome"]["mfe"]>0
    assert len(result["comparisons"])==13
    assert not review.advance()
    assert paper_ledger.audit(paper_desk.FX)==before
    assert review.detail(only["id"])==result
    with db.transaction() as conn,pytest.raises(HTTPException):
        tape.read_report(conn,only["id"])


def test_issuer_lock_and_sibling_share_parent_even_when_resolved(monkeypatch):
    s = prepare(monkeypatch,("NSE","BSE"))
    refresh(s)
    assert candidate_trials.advance(paper_desk.CASH)==2
    s.tick()
    refresh(s)
    s.tick({"NSE":10800,"BSE":10800})
    refresh(s)
    s.now+=330001
    assert review.advance() and review.advance() and not review.advance()
    a,b = review.history()["items"]
    assert a["parent"]==b["parent"]
    assert {a["status"],b["status"]}=={"SHADOW_WIN"}
    assert {a["original"],b["original"]}=={"RESERVED","BLOCKED"}
    blocked = next(i for i in (a,b) if i["original"]=="BLOCKED")
    assert review.detail(blocked["id"])["blocked"]=="ISSUER_LOCK"


def test_no_later_quotes_unknown_and_notified_once(monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    candidate_trials.advance(paper_desk.FX)
    s.now+=330001
    assert not review.advance(lambda:True)
    assert review.advance() and not review.advance()
    row, = review.history()["items"]
    assert row["status"]=="UNKNOWN"
    alerts = [e for e in event_store.page()["items"] if e["stage"]=="SHADOW_REVIEW"]
    assert len(alerts)==1 and alerts[0]["mode"]=="RESEARCH"


@pytest.mark.parametrize("reason",["ISSUER_LOCK","RETRY_COOLDOWN","AFTER_COST_RR","INSTRUMENT_BUSY"])
def test_transient_or_rejected_comparisons_never_identified_as_missed(reason,monkeypatch):
    original = review.grade
    def changed(row,quotes):
        row["sample"]["reason"] = reason
        return original(row,quotes)
    monkeypatch.setattr(review,"grade",changed)
    assert review.example("MISSED_WINNER")["status"]=="SHADOW_WIN"
    assert review.example("AVOIDED_LOSS")["status"]=="SHADOW_LOSS"


@pytest.mark.parametrize("ask,expected",[(10500,"LEVELS_CROSSED"),(10300,"AFTER_COST_RR")])
def test_execute_at_slipped_levels_and_require_net_reward(ask,expected,monkeypatch):
    original = review.grade
    def changed(row,quotes):
        row["sample"]["shadow"]["plans"]["BUY"]["slip"]=5
        quotes[0].update(ask=ask,bid=ask-5)
        return original(row,quotes)
    monkeypatch.setattr(review,"grade",changed)
    result = review.example("MISSED_WINNER")
    assert result["status"]=="FILL_FAILURE" and result["outcome"]["reason"]==expected
    assert result["outcome"]["net"] is None
