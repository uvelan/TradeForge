"""Synthetic ranking. The original paper desk remains the only authority for simulations."""
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
import pytest

from test_paper_runtime import isolated,prepare,refresh
from research_backend.app import agent_rank as rank, agent_points, agent_examples
from research_backend.app import candidate_trials, paper_desk, shadow_review, db, paper_ledger
from research_backend.app.markets import tape
from research_backend.app.markets.contracts import digest


@pytest.mark.parametrize("age,spread,cap,expected",[
    (-1,5,10,0), (0,-1,10,0), (0,0,0,0), (10001,5,10,0),
    (10000,10,10,1), (0,5,10,7500), (0,0,10,10000),
])
def test_invalid_quotes_cannot_increase_quality(age,spread,cap,expected):
    row = agent_examples.candidate_example.sample("FX")
    row.update(ask=row["bid"]+spread,lane={"max_spread_ticks":cap},review_ms=0)
    row["cut"]["assessment"]["primary"]["age_ms"] = age
    assert rank._universe(row)["quality"] == expected


@pytest.mark.parametrize("case,reason",[
    ("CONCENTRATION","SELECTED"),("INDIA","SELECTED"),("CONFLICT","ABSTAIN"),
    ("SPARSE","ABSTAIN"),("OCCUPIED","ABSTAIN")])
def test_illustration(case,reason):
    row = rank.example(case)
    assert row["mode"]=="SYNTHETIC" and row["order_authority"] is False
    verdict = row["verdict"]
    assert verdict["reason"]==reason
    assert len(verdict["selected"])==int(reason=="SELECTED")
    if reason=="SELECTED":
        assert any(d["disposition"]=="GROUP_LIMIT" for d in verdict["decisions"])
        assert "MOVE" in verdict["selected"][0]["version"]
    assert not db.rows("SELECT * FROM desk_report")


def test_latest_unresolved_or_backfilled_points_cannot_refresh_old_score(monkeypatch):
    original = agent_examples._prior
    def stale(row,short):
        now = row["sample"]["cut"]["assessment"]["at_ms"]
        prior = original(row,short)
        prior = [(k,dict(p,recorded_ms=now-1)) for k,p in prior if p["decision_ms"]<now-rank.MAX_AGE]
        recent = original(row,short)[0][1]
        prior.append(("f"*64,dict(recent,baseline_bps=None)))
        return prior
    monkeypatch.setattr(agent_examples,"_prior",stale)
    verdict = rank.example("INDIA")["verdict"]
    assert verdict["reason"]=="ABSTAIN"
    assert {d["reason"] for d in verdict["decisions"]}=={"STALE_SCORE"}


def test_book_cursor_replay_and_actual_attribution(monkeypatch):
    s = prepare(monkeypatch,("EURUSD","AUDUSD"))
    refresh(s)
    assert candidate_trials.advance(paper_desk.FX)==2
    before = paper_ledger.audit(paper_desk.FX)
    assert not rank.advance(lambda:True)
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _:rank.advance(),range(2)))==1
    assert before==paper_ledger.audit(paper_desk.FX)
    decision, = rank.history()["items"]
    key = decision["id"]
    saved = rank.detail(key)
    assert saved["matched"] and saved["verdict"]["reason"]=="ABSTAIN"
    assert {r["reason"] for r in saved["verdict"]["decisions"]}=={"INSUFFICIENT_EVIDENCE"}
    assert all(row["resolved"]==0 for row in saved["metrics"].values())
    s.tick()
    refresh(s)
    s.tick({"AUDUSD":110346,"EURUSD":110346})
    refresh(s)
    s.now+=331000
    assert shadow_review.advance() and shadow_review.advance()
    assert rank.advance() and not rank.advance()
    assert rank.detail(key)==saved
    with db.transaction() as conn:
        conn.execute("BEGIN")
        for summary in candidate_trials.history()["items"]:
            trial = rank.store.one(conn,candidate_trials.KIND,summary["id"])
            assert not agent_points.prior(conn,trial,s.now,shadow_review._version())
            prior = agent_points.prior(conn,trial,s.now+1,shadow_review._version())
            assert len(prior)==1
            pin,point = prior[0]
            assert point["baseline_bps"]>0
            assert agent_points.reopen(conn,trial,[pin],s.now+1)==prior
            with pytest.raises(HTTPException):
                agent_points.reopen(conn,trial,[pin],s.now)
            with pytest.raises(HTTPException):
                tape.read_report(conn,pin)
    monkeypatch.setattr(rank,"implementation",lambda:"0"*64)
    assert rank.detail(key)["matched"] is None


def test_reject_changed_signal_and_unverified_source(monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    candidate_trials.advance(paper_desk.FX)
    with db.transaction() as conn:
        conn.execute("BEGIN")
        _,_,(rows,_) = rank._source(conn)
    row,_ = rows[0]
    row["result"]["trials"][0]["side"]="SELL"
    with pytest.raises(HTTPException,match="Trial result mismatch"):
        rank.compute(rows,recorded=s.now,code=rank.implementation())
    row["result"]["trials"][0]["side"]="BUY"
    row["result"]["order_authority"]=True
    with pytest.raises(HTTPException):
        rank.compute(rows,recorded=s.now,code=digest(["synthetic"]))


def test_fixed_half_hour_bin_never_shops_for_a_winning_result(monkeypatch):
    first = dict(signature="a"*64,identity="b"*64,resolver="c"*64,decision_ms=1800000,
                 recorded_ms=2200000,baseline_bps=None,order_authority=False)
    later = first|dict(decision_ms=2400000,recorded_ms=2800000,baseline_bps=23000)
    monkeypatch.setattr(agent_points,"consume",lambda conn:(None,"d"*64,[first,later]))
    assert agent_points.advance(lambda:False)
    kind = agent_points.PREFIX+first["signature"]
    with db.transaction() as conn:
        only, = rank.store.scan(conn,kind)
        assert rank.store.read(*[only[0],kind,only[1]])==first
