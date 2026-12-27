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


@pytest.mark.parametrize("failure", ["summary", "status.json", "panel.json"])
def test_projection_failure_cannot_interrupt_protection(monkeypatch, tmp_path, failure, capsys):
    sim, path, prior = outstanding(monkeypatch, tmp_path)
    session, cfg = cmp.start(sim.now, None, path)
    original, save = cmp.report, cmp.save
    steps = []

    def report(*args, **kwargs):
        if failure == "summary" and len(steps) < 2:
            raise ValueError("bad summary")
        return original(*args, **kwargs)

    def write(target, data):
        if target.name == failure and len(steps) < 2:
            raise PermissionError("publication denied")
        save(target, data)

    def advance(_):
        steps.append(cmp._checkpoint(path))
        assert len(steps) <= 2
        if failure == "status.json":
            assert (tmp_path / "panel.json").exists()
        if failure == "panel.json":
            assert (tmp_path / "status.json").exists()
        sim.tick(dict.fromkeys(cmp.LOCAL, 110346) if len(steps) == 2 else None)

    monkeypatch.setattr(cmp, "save", write)
    monkeypatch.setattr(cmp, "report", report)
    monkeypatch.setattr(cmp.time, "sleep", advance)
    cmp.monitor(path.parent, session, cfg, None)
    assert len(steps) == 2
    assert not cmp._exposed(cmp._checkpoint(path))
    assert len(cmp._checkpoint(path)["books"]["A"]["state"]["episodes"]) == 4
    assert json.loads((tmp_path / "status.json").read_bytes())["updated_ms"] == sim.now
    assert json.loads((tmp_path / "panel.json").read_bytes())["updated_ms"] == sim.now
    assert capsys.readouterr().out.count("PUBLICATION_DEGRADED") == 1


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


def test_report_handles_none_reason_in_events(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    session, cfg = cmp.start(sim.now, "test", tmp_path/"book.json")
    session["books"]["A"]["events"].append(
        dict(at=sim.now, symbol="EURUSD", status="BLOCKED", reason=None, detail="no reason text"))
    summary = cmp.report(session)
    assert any(r["source"] == "A" and r["reason"] is None for r in summary["rejections"])


def test_step_does_not_emit_expired_when_same_tick_reserves(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    session, cfg = cmp.start(sim.now, "test", tmp_path/"book.json")
    key = cfg.lanes[0].identity
    close_ms = sim.now - sim.now % 60000
    book_data = session["books"]["A"]
    book_data["slots"][key]["retest"] = dict(side="BUY", low=110000, high=110010, close_ms=close_ms)
    book_data["results"][key] = dict(status="WAIT_RETEST", close_ms=close_ms)
    book = cmp.Book(None, close_ms + 60000, "A", book_data, session["reviews"], cfg)
    monkeypatch.setattr(cmp.cycle, "_advance_views",
                        lambda *args, **kwargs: {key: dict(status="RESERVED", reservation="r1", close_ms=close_ms)})
    book.step(cfg, {}, {}, False)
    statuses = [e["status"] for e in book_data["events"]]
    assert "RESERVED" in statuses and "EXPIRED" not in statuses


@pytest.mark.parametrize("include_row_close", [True, False])
def test_step_expires_old_gap_and_tags_new_bar_reservation(monkeypatch, tmp_path, include_row_close):
    sim = prepare(monkeypatch, cmp.LOCAL)
    session, cfg = cmp.start(sim.now, "test", tmp_path/"book.json")
    key = cfg.lanes[0].identity
    old_close = 60_000
    new_close = 120_000
    book_data = session["books"]["A"]
    book_data["slots"][key]["retest"] = dict(side="BUY", low=110000, high=110010, close_ms=old_close)
    book_data["results"][key] = dict(status="WAIT_RETEST", close_ms=old_close)
    book = cmp.Book(None, new_close, "A", book_data, session["reviews"], cfg)
    views = {key: dict(pin=None, assessment=dict(primary=dict(last_close_ms=new_close)))}

    def advance(*args, **kwargs):
        book_data["actions"].append(
            dict(at=new_close, action="RESERVE", data={}, result=dict(status="RESERVED", reservation="r2")))
        row = dict(status="RESERVED", reservation="r2")
        if include_row_close:
            row["close_ms"] = new_close
        return {key: row}

    monkeypatch.setattr(cmp.cycle, "_advance_views", advance)
    book.step(cfg, views, {}, False)
    expired = [e for e in book_data["events"] if e["status"] == "EXPIRED"]
    reserved = [e for e in book_data["events"] if e["status"] == "RESERVED"]
    assert len(expired) == 1 and expired[0]["close_ms"] == old_close
    assert len(reserved) == 1
    assert book_data["actions"][0]["close_ms"] == new_close


def test_step_expires_old_gap_when_cross_bar_returns_open(monkeypatch, tmp_path):
    sim = prepare(monkeypatch, cmp.LOCAL)
    session, cfg = cmp.start(sim.now, "test", tmp_path/"book.json")
    key = cfg.lanes[0].identity
    old_close = 60_000
    new_close = 120_000
    book_data = session["books"]["A"]
    book_data["slots"][key]["retest"] = dict(side="BUY", low=110000, high=110010, close_ms=old_close)
    book_data["results"][key] = dict(status="WAIT_RETEST", close_ms=old_close)
    book = cmp.Book(None, new_close, "A", book_data, session["reviews"], cfg)
    views = {key: dict(pin=None, assessment=dict(primary=dict(last_close_ms=new_close)))}
    monkeypatch.setattr(cmp.cycle, "_advance_views",
                        lambda *args, **kwargs: {key: dict(status="OPEN", reservation="r_other")})
    book.step(cfg, views, {}, False)
    expired = [e for e in book_data["events"] if e["status"] == "EXPIRED"]
    assert len(expired) == 1 and expired[0]["close_ms"] == old_close


def test_outcomes_matches_signal_close_across_minute_duplicates_and_shared_close():
    def reserve(res, identity, at, close_ms, side="BUY", strategy=None):
        row = dict(at=at, action="RESERVE", close_ms=close_ms,
                   data=dict(quote=dict(identity=identity), side=side),
                   result=dict(status="RESERVED", reservation=res))
        if strategy is not None:
            row["strategy"] = strategy
        return row

    def opened(res, at):
        return dict(at=at, action="FILL", data=dict(reservation=res), result=dict(status="OPEN"))

    def empty_book():
        return dict(state=dict(episodes=[], pending={}, positions={}), actions=[], events=[],
                    worst_drawdown=0, peak=0)

    books = {arm: empty_book() for arm in cmp.ARMS}
    # Baseline A has:
    # - r1: EURUSD BUY at close 60_000 (win +100)
    # - r2: EURUSD SELL at close 60_000 (loss -40) -- shares close & identity with r1
    # - r3: GBPUSD BUY at close 120_000 (win +50)
    # - r4: GBPUSD BUY at close 120_000 (win +30) -- duplicate key with r3
    books["A"]["actions"] = [
        reserve("r1", "EURUSD", 60_500, 60_000, side="BUY"),
        reserve("r2", "EURUSD", 60_600, 60_000, side="SELL"),
        reserve("r3", "GBPUSD", 120_100, 120_000, side="BUY"),
        reserve("r4", "GBPUSD", 120_200, 120_000, side="BUY"),
        opened("r1", 61_000), opened("r2", 61_000), opened("r3", 121_000), opened("r4", 121_000),
    ]
    books["A"]["state"]["episodes"] = [
        dict(reservation="r1", native_net=100),
        dict(reservation="r2", native_net=-40),
        dict(reservation="r3", native_net=50),
        dict(reservation="r4", native_net=30),
        dict(reservation="r1", native_net=100),  # duplicate episode record ignored
    ]
    # Arm B takes r1 delayed across the minute boundary (at 120_500 for close 60_000),
    # skips r2 (SELL), and has two partial OPEN rows for ONE reservation matching GBPUSD BUY.
    books["B"]["actions"] = [
        reserve("b1", "EURUSD", 120_500, 60_000, side="BUY"),
        reserve("b3", "GBPUSD", 180_500, 120_000, side="BUY"),
        opened("b1", 121_000),
        opened("b3", 181_000),
        opened("b3", 181_100),  # duplicate/partial OPEN for same reservation counts once
    ]
    # Arm C takes BUY on a different strategy label so it does not match A's r1.
    books["C"]["actions"] = [
        reserve("c1", "EURUSD", 60_500, 60_000, side="BUY", strategy="OTHER"),
        opened("c1", 61_000),
    ]
    session = dict(status="MONITORING", updated_ms=200_000, started_ms=0, end_ms=999_999,
                   ready=4, closes={}, run="t", order_authority=False, diagnostic_only=True,
                   version=2, reviews={}, books=books)
    rows = {r["arm"]: r for r in cmp.outcomes(session)["rows"]}
    assert (rows["A"]["missed_winners"], rows["A"]["avoided_losses"],
            rows["A"]["skipped_baseline_net_cents"]) == (0, 0, 0)
    # B matched r1 (delayed across minute) and ONE of r3/r4; skipped r2 (-40) and r4 (+30).
    assert (rows["B"]["missed_winners"], rows["B"]["avoided_losses"],
            rows["B"]["skipped_baseline_net_cents"]) == (1, 1, -10)
    # C's OTHER strategy did not match any baseline trade.
    assert (rows["C"]["missed_winners"], rows["C"]["avoided_losses"],
            rows["C"]["skipped_baseline_net_cents"]) == (3, 1, 140)


def test_project_comparison_enforces_strict_top_level_types():
    base = dict(version=2, order_authority=False, diagnostic_only=True, status="MONITORING",
                updated_ms=1000, ready=4, setups=0, review_start_ms=1000,
                reviewers={k:dict(count=0,approvals=0,errors=0,latency_ms=None) for k in cmp.ARMS["D"]},
                rows=[dict(arm=k,attempts=0,fills=0,open=0,pending=0,closed=0,wins=0,net_cents=0,
                           drawdown_cents=0,latest=None) for k in cmp.ARMS])
    assert agent_live_ai.project_comparison(base, 2000) is not None
    for field, bad_values in (
        ("version", (True, 1.0, 2.0, "2")),
        ("order_authority", (0, "false", None)),
        ("diagnostic_only", (1, "true", None)),
        ("updated_ms", (True, 1000.0, "1000")),
        ("ready", (True, 4.0, "4")),
        ("setups", (False, 0.0, "0")),
        ("review_start_ms", (True, 1000.0, "1000", None)),
        ("status", (1, None)),
    ):
        for bad in bad_values:
            assert agent_live_ai.project_comparison(dict(base, **{field: bad}), 2000) is None
    without_review_start = {k: v for k, v in base.items() if k != "review_start_ms"}
    for bad in (True, 1000.0, "1000", None):
        assert agent_live_ai.project_comparison(dict(without_review_start, started_ms=bad), 2000) is None
    assert agent_live_ai.project_comparison(dict(base, rejections="bad"), 2000) is None
