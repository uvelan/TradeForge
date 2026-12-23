"""No broker, network or model weights required for the comparison tests."""
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from test_paper_runtime import isolated, prepare, change
from research_backend.app import agent_live_ai, config, paper_ledger, paper_desk
from research_backend.app.paper_budget import Blocked
from scripts import ai_comparison as cmp, ai_comparison_models as models


def approve(at):
    return dict(verdict="PASS", reason="ALIGNED", finished_ms=at, latency_ms=1)


def outstanding(monkeypatch, folder):
    sim = prepare(monkeypatch, cmp.LOCAL)
    monkeypatch.setattr(cmp, "BASE", folder)
    day = datetime.fromtimestamp(sim.now / 1000, UTC).date()
    path = folder / str(day) / "book.json"
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    sim.tick()
    cmp.tick(session, cfg)
    assert len(session["books"]["A"]["state"]["positions"]) == 4
    cmp.save(path, session)
    return sim, path, session


def test_emergency_restart_drains_without_models_and_preserves_original_desk(monkeypatch, tmp_path):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    change("EMERGENCY")
    original = paper_ledger.audit(paper_desk.FX)
    monkeypatch.setattr(cmp, "_reviewers", lambda: pytest.fail("Drain must not load MT5 or models"))
    monkeypatch.setattr(cmp.time, "sleep", lambda _: pytest.fail("Unexpected recovery retry"))
    sim.tick()
    cmp.watch(path.parent)
    saved = cmp._checkpoint(path)
    assert saved["status"] == "STOPPED" and not cmp._exposed(saved)
    assert saved["config"] == prior["config"] and saved["run"] == "pinned"
    assert len(saved["books"]["A"]["state"]["episodes"]) == 4
    assert paper_ledger.audit(paper_desk.FX) == original


def test_paused_restart_protects_existing_risk_without_new_reservations(monkeypatch, tmp_path):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    change("PAUSE")
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg, protect_only=True)
    assert session["status"] == "PAUSED" and cmp._exposed(session)
    change("RESUME")
    sim.tick(dict.fromkeys(cmp.LOCAL, 110346))
    cmp.tick(session, cfg, protect_only=True)
    assert not cmp._exposed(session)
    assert cmp.report(session)["rows"][0]["net_cents"] == 1164
    assert [row["attempts"] for row in cmp.report(session)["rows"]] == [4, 0, 0, 0, 0, 0]


def test_next_utc_day_cannot_replace_unpriced_prior_book(monkeypatch, tmp_path, capsys):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    tomorrow = tmp_path / str(datetime.fromtimestamp(sim.now / 1000, UTC).date() + timedelta(days=1))
    sim.now += 86_400_000
    monkeypatch.setattr(cmp, "_reviewers", lambda: pytest.fail("Recovery must precede any model restoration"))
    monkeypatch.setattr(cmp.time, "sleep", lambda _: (_ for _ in ()).throw(InterruptedError()))
    with pytest.raises(InterruptedError):
        cmp.watch(tomorrow)
    saved = cmp._checkpoint(path)
    assert saved["status"] == "DRAINING" and cmp._session_folder(tomorrow) == path.parent
    assert all(p["unpriced"] for p in saved["books"]["A"]["state"]["positions"].values())
    assert saved["run"] == prior["run"] and saved["config"] == prior["config"]
    assert "RECONCILIATION_REQUIRED" in capsys.readouterr().out
    assert set(cmp.outcomes(saved)["reconciliation"]["blocked"]) == set(cmp.LOCAL)
    assert not (tomorrow / "book.json").exists()


@pytest.mark.parametrize("restart", [False, True])
def test_pause_resume_between_polls_cannot_fill_existing_orders(monkeypatch, tmp_path, restart):
    sim = prepare(monkeypatch, cmp.LOCAL)
    path = tmp_path / "book.json"
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    assert all(r["pending"] == (4 if r["arm"] == "A" else 0) for r in cmp.report(session)["rows"])
    cmp.save(path, session)
    original_control = session["control_revision"]
    change("PAUSE")
    change("RESUME")  # both receipts at the exact same mocked millisecond
    sim.tick()
    if restart:
        session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    assert session["control_revision"] != original_control
    assert session["status"] == "STOPPED" and not cmp._exposed(session)
    assert all(row["fills"] == 0 for row in cmp.report(session)["rows"])


def test_emergency_resume_between_polls_latches_drain_after_restart(monkeypatch, tmp_path):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    change("EMERGENCY")
    change("RESUME")
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    assert session["status"] == "DRAINING" and cmp._exposed(session)
    cmp.save(path, session)
    sim.tick()
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    assert session["status"] == "STOPPED"
    assert len(session["books"]["A"]["state"]["episodes"]) == 4
    assert session["config"] == prior["config"]


def test_rebind_with_same_plan_revokes_previous_lanes(monkeypatch, tmp_path):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    change("PAUSE")
    session, cfg = cmp.start(sim.now, "pinned", path)
    cmp.tick(session, cfg)
    assert session["status"] == "PAUSED"
    change("REBIND", sim, ["EURUSD"])
    sim.tick()
    cmp.tick(session, cfg)
    assert session["status"] == "STOPPED" and not cmp._exposed(session)
    assert session["config"] == prior["config"]


def test_legacy_exposure_drains_without_assuming_control_history(monkeypatch, tmp_path):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    prior.pop("control_revision")
    prior.pop("control_state")
    cmp.save(path, prior)
    session, cfg = cmp.start(sim.now, "pinned", path)
    assert session["status"] == "DRAINING"
    sim.tick()
    cmp.tick(session, cfg)
    assert session["status"] == "STOPPED" and not cmp._exposed(session)


def test_legacy_flat_book_keeps_history_but_discards_retests(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    path = tmp_path / "book.json"
    session, cfg = cmp.start(sim.now, "pinned", path)
    sim.tick(dict.fromkeys(cmp.LOCAL, 110060))
    cmp.tick(session, cfg)
    assert not cmp._exposed(session) and any("retest" in s for s in session["books"]["A"]["slots"].values())
    revision = session.pop("control_revision")
    session.pop("control_state")
    cmp.save(path, session)
    resumed, cfg = cmp.start(sim.now, "pinned", path)
    assert resumed["control_revision"] == revision and resumed["reviews"] == session["reviews"]
    assert not any("retest" in s for b in resumed["books"].values() for s in b["slots"].values())
    sim.tick()
    cmp.tick(resumed, cfg)
    assert not cmp._exposed(resumed)


def test_changed_registry_keeps_unpriced_positions_and_reconciliation_reason(monkeypatch, tmp_path):
    sim, path, _ = outstanding(monkeypatch, tmp_path)
    session, cfg = cmp.start(sim.now, "pinned", path)

    def unavailable(*args):
        raise Blocked("REGISTRY_CHANGED")

    monkeypatch.setattr(cmp.cycle, "_snapshot", unavailable)
    cmp.tick(session, cfg)
    assert session["status"] == "DRAINING"
    assert session["reconciliation"]["blocked"] == dict.fromkeys(cmp.LOCAL, "REGISTRY_CHANGED")
    assert all(p["unpriced"] for p in session["books"]["A"]["state"]["positions"].values())


def test_changed_model_cancels_pending_with_original_config(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    path = tmp_path / "book.json"
    session, cfg = cmp.start(sim.now, "original", path)
    cmp.tick(session, cfg)
    assert cmp._exposed(session)
    cmp.save(path, session)
    sim.tick()
    resumed, pinned = cmp.start(sim.now, "different", path)
    cmp.tick(resumed, pinned)
    assert pinned == cfg and resumed["run"] == "original"
    assert resumed["status"] == "STOPPED" and not cmp._exposed(resumed)
    assert all(r["fills"] == 0 for r in cmp.report(resumed)["rows"])


def test_independent_books_and_causal_reviews(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    before = paper_ledger.audit(paper_desk.FX)
    path = tmp_path/"book.json"
    session, cfg = cmp.start(sim.now, "test", path)
    cmp.tick(session, cfg)
    assert len(session["reviews"]) == 4
    assert [r["pending"] for r in cmp.report(session)["rows"]] == [4,0,0,0,0,0]
    for r in session["reviews"].values():
        r["ml"] = approve(sim.now+100)
        r["gemma"] = approve(sim.now+600)
        r["bonsai"] = dict(approve(sim.now), verdict="SKIP", reason="CONFLICT")
    sim.tick()
    cmp.tick(session, cfg)
    assert [r["open"] for r in cmp.report(session)["rows"]] == [4,0,0,0,0,0]
    assert [r["pending"] for r in cmp.report(session)["rows"]] == [0,4,0,0,0,0]
    sim.tick()
    cmp.tick(session, cfg)
    assert [r["pending"] for r in cmp.report(session)["rows"]] == [0,0,4,0,4,0]
    sim.tick()
    cmp.tick(session, cfg)
    assert [r["open"] for r in cmp.report(session)["rows"]] == [4,4,4,0,4,0]
    cmp.save(path,session)
    session,cfg = cmp.start(sim.now,"test",path)
    sim.tick(dict.fromkeys(cmp.LOCAL,110346))
    cmp.tick(session,cfg)
    assert [r["net_cents"] for r in cmp.report(session)["rows"]] == [1164,1164,1164,0,1164,0]
    assert [r["missed_winners"] for r in cmp.outcomes(session)["rows"]] == [0,0,0,4,0,4]
    assert cmp.outcomes(session)["rows"][-1]["skipped_baseline_net_cents"] == 1164
    assert paper_ledger.audit(paper_desk.FX) == before


def test_all_pass_still_requires_retest_and_respects_pause(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    sim.tick(dict.fromkeys(cmp.LOCAL,110060))
    session,cfg = cmp.start(sim.now,"test",tmp_path/"book.json")
    cmp.tick(session,cfg)
    for r in session["reviews"].values():
        r.update({k:approve(sim.now) for k in cmp.ARMS["D"]})
    sim.tick(dict.fromkeys(cmp.LOCAL,110060))
    cmp.tick(session,cfg)
    assert all(row["attempts"] == 0 for row in cmp.report(session)["rows"])
    sim.tick()
    cmp.tick(session,cfg)
    assert all(row["pending"] == 4 for row in cmp.report(session)["rows"])
    change("PAUSE")
    sim.tick()
    cmp.tick(session,cfg)
    assert session["status"] == "PAUSED"
    assert all(row["pending"] == row["open"] == 0 for row in cmp.report(session)["rows"])


def test_expired_stale_and_vetoed_reviews_cannot_open():
    row = dict(facts=dict(close_ms=1000), ml=approve(1005), gemma=approve(1006), bonsai=approve(1010))
    assert cmp.waiting("D",row,1011,1009)
    assert not cmp.waiting("C",row,1011,1009)
    with pytest.raises(Blocked,match="REVIEW_EXPIRED"):
        cmp.waiting("D",row,61000,61000)
    row["ml"].update(verdict="SKIP", reason="BELOW_CUTOFF")
    for arm in "BCD":
        with pytest.raises(Blocked,match="ML_BELOW_CUTOFF"):
            cmp.waiting(arm,row,1011,1011)


def test_single_reviewers_are_independent_of_ml_and_each_other():
    row = dict(facts=dict(close_ms=1000), gemma=approve(1010))
    assert not cmp.waiting("E",row,1011,1011)
    assert cmp.waiting("F",row,1011,1011)
    row.update(ml=dict(approve(1010),verdict="SKIP",reason="UNAVAILABLE"),
               gemma=dict(approve(1010),verdict="SKIP",reason="CONFLICT"), bonsai=approve(1010))
    assert not cmp.waiting("F",row,1011,1011)
    with pytest.raises(Blocked,match="GEMMA_CONFLICT"):
        cmp.waiting("E",row,1011,1011)


def test_gemma_sell_alignment_and_inconsistent_labels():
    facts = dict(symbol="EURUSD", side="SELL", move_15m=-32, move_60m=-88, spread=4,
                 high=106913,low=106907,bars=[{},dict(open=106918,close=106903),dict(open=106903,close=106897)])
    answer = {"assessment":"ALIGNED"}
    def respond(req):
        data = json.loads(req.content)
        assert "direction_adjusted_15m" in data["messages"][0]["content"]
        allowed = data["format"]["properties"]["assessment"]["enum"]
        assert ("CONFLICT" in allowed) == (facts["move_15m"] > 0)
        return httpx.Response(200,json=dict(model="gemma3:4b",done=True,done_reason="stop",
                                            message=dict(content=json.dumps(answer))))
    with httpx.Client(base_url=models.LOCAL,transport=httpx.MockTransport(respond)) as client:
        assert models.review(client,"gemma",facts)["verdict"] == "PASS"
        answer["assessment"] = "CONFLICT"
        with pytest.raises(ValueError):
            models.review(client,"gemma",facts)
        facts["move_15m"] = 32
        result = models.review(client,"gemma",facts)
        assert result["verdict"] == "SKIP" and "15m" in result["detail"]
        answer["assessment"] = "ALIGNED"
        with pytest.raises(ValueError):
            models.review(client,"gemma",facts)


def test_local_models_fail_closed_on_malformed_or_unexpected_outputs():
    reply = dict(model="bonsai-2:27b", done=True, done_reason="stop",
                 message=dict(content=json.dumps(dict(verdict="PASS",reason="ALIGNED"))))
    def respond(req):
        assert str(req.url) == "http://127.0.0.1:11434/api/chat"
        return httpx.Response(200,json=reply)
    with httpx.Client(base_url=models.LOCAL,transport=httpx.MockTransport(respond)) as client:
        assert models.review(client,"bonsai",{})["verdict"] == "PASS"
        reply["model"] = "unexpected"
        with pytest.raises(ValueError):
            models.review(client,"bonsai",{})
        reply["model"] = "bonsai-2:27b"
        for content in ('', '{"verdict":"PASS","reason":"CONFLICT"}',
                        '{"verdict":"PASS","reason":"ALIGNED","entry":1}'):
            reply["message"]["content"] = content
            assert models.measured(models.review,client,"bonsai",{})["verdict"] == "SKIP"


def test_upgrade_keeps_open_books_and_does_not_backfill(monkeypatch,tmp_path):
    sim = prepare(monkeypatch,cmp.LOCAL)
    path = tmp_path/"book.json"
    old,cfg = cmp.start(sim.now,"test",path)
    old["version"] = 1
    for arm in "EF":
        del old["books"][arm]
    cmp.tick(old,cfg)
    sim.tick()
    cmp.tick(old,cfg)
    assert len(old["books"]["A"]["state"]["positions"]) == 4
    cmp.save(path,old)
    sim.tick()
    session,cfg = cmp.start(sim.now,"test",path)
    assert not cmp.current_reviews(session) and session["reviews"] == old["reviews"]
    assert all(session["books"][k] == old["books"][k] for k in "ABCD")
    cmp.tick(session,cfg)
    assert [r["open"] for r in cmp.report(session)["rows"]] == [4,0,0,0,0,0]
    assert not any(session["books"][k]["actions"] for k in "EF")
    assert not cmp.current_reviews(session)


def test_all_veto_details_are_logged_even_after_first_veto(monkeypatch,tmp_path):
    sim = prepare(monkeypatch,cmp.LOCAL)
    session,cfg = cmp.start(sim.now,"test",tmp_path/"book.json")
    cmp.tick(session,cfg)
    for row in session["reviews"].values():
        for name in cmp.ARMS["D"]:
            row[name] = dict(approve(sim.now),verdict="SKIP",reason="UNCERTAIN",detail=name+" evidence")
    sim.tick()
    cmp.tick(session,cfg)
    idle = dict(status="BLOCKED",reason="WAIT_OVERLAP",detail="waiting",at=sim.now,symbol="EURUSD")
    session["books"]["E"]["events"].append(idle)
    assert not cmp.is_decision(idle) and cmp.is_decision(dict(idle,had_setup=True))
    view = agent_live_ai.project_comparison(cmp.report(session),sim.now)
    assert len(view["rejections"]) == 12
    for arm,name in zip("BCDEF",("ml","ml","ml","gemma","bonsai")):
        latest = next(r["latest"] for r in view["rows"] if r["arm"]==arm)
        assert latest["detail"] == name+" evidence"


def test_review_queue_independent_and_late_pass_fails_closed(monkeypatch):
    from concurrent.futures import Future
    monkeypatch.setattr(models.live,"clock",lambda:1050)
    records = {"a":dict(facts=dict(close_ms=1000),context=dict(changes={}),
                        ml=dict(approve(1010),verdict="SKIP",reason="UNAVAILABLE"))}
    worker = models.Reviewers(None,None)
    def submit(call,fn,facts,name):
        result = Future()
        result.set_result(approve(61000 if name=="gemma" else 1020))
        return result
    monkeypatch.setattr(worker.local,"submit",submit)
    try:
        worker.poll(records)
        worker.poll(records)
        assert records["a"]["gemma"]["reason"] == "EXPIRED"
        assert records["a"]["bonsai"]["verdict"] == "PASS"
    finally:
        worker.shutdown()


def test_comparison_projection_is_private_and_expires(monkeypatch,tmp_path):
    monkeypatch.setattr(config,"MARKET_DIR",tmp_path)
    path = tmp_path/"ai-data"/"fx-comparison"/"status.json"
    data = dict(version=2, order_authority=False, diagnostic_only=True, status="MONITORING",
                updated_ms=1000, ready=4, setups=0, private="hidden",
                reviewers={k:dict(count=0,approvals=0,errors=0,latency_ms=None) for k in cmp.ARMS["D"]},
                rows=[dict(arm=k,attempts=0,fills=0,open=0,pending=0,closed=0,wins=0,net_cents=0,
                           drawdown_cents=0,latest=None,private="hidden") for k in cmp.ARMS])
    cmp.save(path,data)
    assert "hidden" not in json.dumps(agent_live_ai.comparison(2000))
    assert agent_live_ai.comparison(32000)["status"] == "STALE"
    cmp.save(path,dict(data,version=1,rows=data["rows"][:4]))
    assert len(agent_live_ai.comparison(2000)["rows"]) == 4
    cmp.save(path,dict(data,order_authority=True))
    assert agent_live_ai.comparison(2000) is None
