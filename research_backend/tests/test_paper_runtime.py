"""Interactive worker and persistent protection with synthetic, fenced observations."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, event_store, paper_desk as desk, paper_runtime as runtime
from research_backend.app import evaluation_pool, paper_session, paper_ledger
from research_backend.app.markets import providers, routes, stream_plan, instrument_registry as registry
from research_backend.app.paper_budget import Blocked
from scripts.paper_example import Example

POLICY = dict(usd_cents=1_000_000,inr_paise=10_000_000,win_target=1,max_attempts=3,
              min_rr_bps=15000,retry_ms=0)


@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"bridge.db")
    db.initialize()
    for name in ("env","client","read"):
        monkeypatch.setattr(providers,name,lambda *a,**k:pytest.fail("Provider access attempted"))
    yield
    for table in ("market_ticket","market_ticket_event","market_capture","desk_forward","market_quote"):
        assert not db.rows("SELECT * FROM "+table)


def prepare(monkeypatch,symbols=("AUDUSD",),active=None,**limits):
    s = Example(symbols)
    monkeypatch.setattr(providers,"now",lambda:s.now)
    s.setup()
    s.warm()
    # Keep the real worker pool and its deadlines on the scenario clock.
    # Host scheduling delays must not consume simulated evaluation time.
    start_ms = s.now
    monkeypatch.setattr(evaluation_pool, "monotonic", lambda: (s.now - start_ms) / 1000)
    s.owners = {stream:("1"*32,gen) for stream,(gen,_) in s.books.items()}
    change("ENABLE",s,active,policy=POLICY|limits)
    return s


def change(action,s=None,names=None,**extra):
    state = runtime.snapshot("TEST")
    if s:
        extra.update(consent=True,plan=state["plan"],registry_id=state["registry_id"],
                     identities=[s.ids[n] for n in (names or s.ids)])
    runtime.change(desk.Change(action=action,revision=state["revision"],**extra))


def refresh(s):
    runtime.tick(s.owners)
    return runtime.snapshot("TEST")["lanes"]


def test_simulated_evaluation_overrun_still_blocks_entry(monkeypatch):
    from research_backend.app import paper_baselines

    s = prepare(monkeypatch)
    signal = paper_baselines.signal

    def delayed_signal(item, assessment):
        s.now += 151
        return signal(item, assessment)

    monkeypatch.setattr(paper_baselines, "signal", delayed_signal)
    row, = refresh(s)
    assert (row["status"], row["reason"], row["attempts"]) == ("BLOCKED", "TIMEOUT", 0)
    assert not paper_ledger.audit(desk.FX)["pending"]


def test_gap_waits_for_fresh_retest_without_spending_attempt(monkeypatch):
    s = prepare(monkeypatch)
    s.tick({"AUDUSD": 110060})
    row, = refresh(s)
    assert (row["status"], row["attempts"]) == ("WAIT_RETEST", 0)
    assert not paper_ledger.audit(desk.FX)["pending"]
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick({"AUDUSD": 110035})
    row, = refresh(s)
    assert (row["status"], row["attempts"]) == ("RESERVED", 1)
    assert refresh(s)[0]["status"] == "WAIT_QUOTE"
    s.tick({"AUDUSD": 110035})
    assert refresh(s)[0]["status"] == "OPEN"


def test_gap_smaller_than_spread_is_consumed(monkeypatch):
    s = prepare(monkeypatch)
    renew(s, s.now+60000, [110000, 110020, 110001])
    row, = refresh(s)
    assert (row["reason"], row["attempts"]) == ("FVG_BELOW_SPREAD", 0)
    s.tick({"AUDUSD": 110000}, ask=110001)
    assert refresh(s)[0]["status"] == "WAIT_BAR"
    assert not paper_ledger.audit(desk.FX)["pending"]


def test_gap_equal_spread_then_widening_on_first_tick_cancels(monkeypatch):
    s = prepare(monkeypatch)
    renew(s, s.now+60000, [110000, 110020, 110005])
    s.tick({"AUDUSD": 110004})
    assert refresh(s)[0]["status"] == "RESERVED"
    s.tick({"AUDUSD": 110002}, ask=110008)
    s.tick({"AUDUSD": 110002})
    row, = refresh(s)
    assert (row["status"], row["reason"]) == ("CANCELLED", "FVG_BELOW_SPREAD")
    assert not paper_ledger.audit(desk.FX)["positions"]


def test_bearish_gap_needs_movement_before_edge_touch(monkeypatch):
    s = prepare(monkeypatch)
    renew(s, s.now+60000, [110040, 110020, 110000])
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick()
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick({"AUDUSD":109995})
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick()
    assert refresh(s)[0]["status"] == "RESERVED"
    s.tick()
    assert refresh(s)[0]["quantity"] == -1000


def test_gap_breach_inside_packet_cannot_rearm(monkeypatch):
    s = prepare(monkeypatch)
    s.tick({"AUDUSD":110060})
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick({"AUDUSD":109999})
    s.tick({"AUDUSD":110030})
    assert refresh(s)[0]["reason"] == "FVG_INVALIDATED"
    assert refresh(s)[0]["attempts"] == 0
    assert not paper_ledger.audit(desk.FX)["pending"]


def test_gap_does_not_survive_pause_or_next_bar(monkeypatch):
    s = prepare(monkeypatch)
    s.tick({"AUDUSD":110060})
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    change("PAUSE")
    change("RESUME")
    s.tick({"AUDUSD":110030})
    assert refresh(s)[0]["status"] == "WAIT_BAR"
    s.tick({"AUDUSD":110060}, delay=30000)
    s.tick({"AUDUSD":110060}, delay=30000)
    assert refresh(s)[0]["status"] == "WAIT_RETEST"
    s.tick({"AUDUSD":110060}, delay=30000)
    s.tick({"AUDUSD":110029}, delay=30000)
    assert refresh(s)[0]["attempts"] == 0
    assert not paper_ledger.audit(desk.FX)["pending"]


def test_mt5_burst_uses_each_pending_pairs_first_tick(monkeypatch):
    s = prepare(monkeypatch, ("EURUSD", "GBPUSD", "NZDUSD"))
    assert [lane["status"] for lane in refresh(s)] == ["RESERVED"] * 3
    submitted = s.now
    s.now += 2800
    # One recorder publication, with a pre-latency tick and later better prices.
    s.append([(submitted + 18, {"EURUSD": 110041}),
              (submitted + 598, {"GBPUSD": 110039}),
              (submitted + 609, {"GBPUSD": 110038}),
              (submitted + 623, {"EURUSD": 110040}),
              (submitted + 802, {"NZDUSD": 110038}),
              (submitted + 1200, dict.fromkeys(s.ids, 110030))], received_ms=s.now)
    assert [lane["status"] for lane in refresh(s)] == ["OPEN"] * 3
    state = paper_ledger.audit(desk.FX)
    actual = {p["item"]["symbol"]: (p["opened_ms"]-submitted, p["lots"][0][0])
              for p in state["positions"].values()}
    assert actual == {"EURUSD": (623, 110046), "GBPUSD": (598, 110045), "NZDUSD": (802, 110044)}
    assert not state["pending"]


def test_restart_and_rebind_cannot_erase_a_win(monkeypatch):
    s = prepare(monkeypatch,("AUDUSD","EURUSD"),active=["AUDUSD"])
    assert refresh(s)[0]["status"] == "RESERVED"
    s.tick()
    assert refresh(s)[0]["status"] == "OPEN"
    s.tick({"AUDUSD":110346})
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(runtime.tick,[s.owners,s.owners]))
    lane = refresh(s)[0]
    assert lane["wins"] == lane["targets"] == lane["attempts"] == 1
    assert lane["net"] == 291 and lane["reason"] == "WIN_TARGET_REACHED"
    change("PAUSE")
    change("REBIND",s,["EURUSD"])
    change("REBIND",s,["AUDUSD"])
    change("RESUME")
    assert refresh(s)[0]["reason"] == "WIN_TARGET_REACHED"
    assert len(paper_ledger.audit(desk.FX)["episodes"]) == 1
    assert sum(e["stage"]=="WIN_LOCK" for e in event_store.page()["items"]) == 1
    with pytest.raises(Blocked,match="SUPERVISED_ACCOUNT"):
        paper_session.step(desk.FX,"bypass")


def test_two_pools_owner_fence_pause_and_stale_revision(monkeypatch):
    s = prepare(monkeypatch,("AUDUSD","NZDUSD","NSE","BSE"))
    old = runtime.snapshot("TEST")
    runtime.tick({})
    assert {row["reason"] for row in runtime.snapshot("TEST")["lanes"]} == {"WAITING_FOR_OWNER"}
    rows = refresh(s)
    assert [r["status"] for r in rows].count("RESERVED") == 3
    assert [r["reason"] for r in rows].count("ISSUER_LOCK") == 1
    assert len(paper_ledger.audit(desk.CASH)["pending"]) == 1
    assert len(paper_ledger.audit(desk.FX)["pending"]) == 2
    change("PAUSE")
    s.tick()
    assert all(r["quantity"]==0 for r in refresh(s))
    for name in desk.FX,desk.CASH:
        assert not paper_ledger.audit(name)["pending"]
    with pytest.raises(Blocked,match="CONTROL_CHANGED"):
        runtime.change(desk.Change(action="RESUME",revision=old["revision"]))


def test_emergency_persists_and_new_process_must_reacquire(monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    assert refresh(s)[0]["quantity"] == 1000
    change("EMERGENCY")
    runtime.tick({})
    assert runtime.snapshot("TEST")["lanes"][0]["status"] == "UNPRICED"
    with pytest.raises(Blocked,match="RECONCILE_FIRST"):
        change("RESUME")
    s.tick()
    lane = refresh(s)[0]
    assert lane["quantity"] == lane["wins"] == 0 and lane["net"] == -15
    assert runtime.snapshot("TEST")["state"] == "EMERGENCY"
    assert refresh(s)[0]["reason"] == "FLATTEN"
    change("RESUME")
    assert runtime.snapshot("TEST")["state"] == "RUNNING"


def test_silent_idle_and_protection_while_paused(monkeypatch):
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    refresh(s)
    change("PAUSE")
    s.tick({"AUDUSD":109946})
    lane = refresh(s)[0]
    assert lane["quantity"] == 0 and lane["net"] == -109
    assert lane["attempts"] == 1 and lane["wins"] == 0
    refresh(s)
    before = paper_session.latest(desk.FX)
    for _ in range(4):
        s.tick()
        assert refresh(s)[0]["reason"] == "PAUSED"
    assert paper_session.latest(desk.FX) == before


def test_controls_are_local_consent_scoped_and_redacted(monkeypatch):
    s = prepare(monkeypatch)
    app=FastAPI()
    app.include_router(routes.router)
    route="/api/markets/paper-controls"
    client=TestClient(app,client=("127.0.0.1",1000),base_url="http://127.0.0.1:8000")
    assert client.get(route).status_code == 403
    app.state.paper_worker=runtime.Worker(SimpleNamespace(owners=s.owners))
    reply=client.get(route)
    assert reply.status_code==200 and "source_id" not in reply.text and "mapping_version" not in reply.text
    req=dict(action="PAUSE",revision=reply.json()["revision"])
    assert client.post(route,json=req).status_code==403
    headers={"origin":"http://127.0.0.1:4180"}
    assert client.post(route,json=req|dict(consent=True),headers=headers).status_code==422
    assert client.post(route,json=req,headers=headers).json()["state"]=="PAUSED"
    assert client.post(route,json=req,headers=headers).status_code==409
    app.state.desk_preview=True
    assert client.get(route).status_code==403


def test_rebind_does_not_reuse_cancelled_bar(monkeypatch):
    s = prepare(monkeypatch,("AUDUSD","EURUSD"),active=["AUDUSD"])
    assert refresh(s)[0]["status"] == "RESERVED"
    change("PAUSE")
    change("REBIND",s,["EURUSD"])
    change("REBIND",s,["AUDUSD"])
    change("RESUME")
    assert refresh(s)[0]["status"] == "WAIT_BAR"
    assert paper_ledger.audit(desk.FX)["pending"] == {}


def test_emergency_requires_matching_reconnected_instrument(monkeypatch):
    from research_backend.app.markets import stream_store
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    refresh(s)
    off = stream_plan.change(stream_plan.Change(action="STOP",revision=s.config.revision))
    change("EMERGENCY")
    assert refresh(s)[0]["status"] == "UNPRICED"
    plan = stream_plan.change(stream_plan.Change(action="START",registry_id=s.config.registry_id,
                                                revision=off["revision"],consent=True))
    s.groups = plan["groups"]
    stream = s.groups[0]["stream_id"]
    generation = stream_store.claim(stream,"1"*32)["generation"]
    s.books[stream] = generation, 0
    s.owners = {stream:("1"*32,generation)}
    s.tick()
    assert refresh(s)[0]["status"] == "CLOSED"
    assert not paper_ledger.audit(desk.FX)["positions"]
    with pytest.raises(Blocked,match="PLAN_CHANGED"):
        change("RESUME")


def test_fx_daily_loss_anchor_survives_utc_midnight():
    from research_backend.app import paper_goals
    from datetime import datetime
    account = paper_ledger.Account(portfolio="clock",currency="USD",capital=10000,risk_limit=200)
    at = int(datetime.fromisoformat("2026-02-04T23:55:00Z").timestamp()*1000)
    current = paper_goals.session_id(dict(venue="FX"),at)
    next_at = at+10*60000
    assert paper_goals.session_id(dict(venue="FX"),next_at) == current
    state = paper_ledger._initial(account.model_dump(),at)
    state.update(cash=9900,risk_session=current)
    state["unsettled"].append(dict(amount=0,currency="USD"))
    rate = dict(evidence="a"*64,inr_numerator=83,usd_denominator=1,observed_ms=next_at,received_ms=next_at)
    updated,_ = paper_ledger._transition(state,"SETTLE",rate,next_at,{"risk_session":current})
    assert updated["day_open"] == 10000 and updated["cash"] == 9900


def test_final_cancel_notifies_once(monkeypatch):
    s = prepare(monkeypatch,max_attempts=1)
    refresh(s)
    change("PAUSE")
    change("RESUME")
    assert refresh(s)[0]["reason"] == "ATTEMPT_LIMIT"
    assert sum(e["stage"]=="ATTEMPT_LOCK" for e in event_store.page()["items"]) == 1


def renew(s, start, prices):
    from research_backend.app.markets import stream_store
    s.now = start+60000*len(prices)+2001
    stream = s.groups[0]["stream_id"]
    state = stream_store.claim(stream,"1"*32)
    s.books[stream] = state["generation"],state["cursor"]
    s.owners = {stream:("1"*32,state["generation"])}
    s.prices = {s.symbols[0]:prices[-1]}
    s.append([(start+i*60000+1000,{s.symbols[0]:price}) for i,price in enumerate(prices)]+[(s.now,s.prices)])


def test_first_quote_after_new_york_cut_cannot_reuse_old_bars(monkeypatch):
    from datetime import datetime
    s = prepare(monkeypatch)
    boundary = int(datetime.fromisoformat("2026-02-04T22:00:00Z").timestamp()*1000)
    renew(s,boundary-180000,[110000,110020,110040])
    assert refresh(s)[0]["reason"] == "SESSION_WARMUP"
    assert not paper_ledger.audit(desk.FX)["pending"]


def test_loss_partial_profit_duplicate_close_then_next_eligible_day(monkeypatch):
    from research_backend.app import paper_goals
    s = Example(["NSE"])
    monkeypatch.setattr(providers,"now",lambda:s.now)
    s.setup()
    s.config.account.currency = "INR"
    s.config.goals = paper_goals.Policy(retry_ms=0)
    paper_session.start(s.config)
    s.warm()
    key = s.ids["NSE"]
    s.step("first")
    s.tick()
    s.step("open")
    s.tick({"NSE":10110})
    loss = s.step("loss")["results"][key]["episode_net"]
    assert loss < 0
    renew(s, (s.now//60000+1)*60000,[10000,10100,10100,10100,10100,10100,10200])
    assert s.step("reconnect")["results"][key]["reason"] == "SOURCE_CHANGED"
    assert s.step("retry")["results"][key]["status"] == "RESERVED"
    s.tick()
    s.step("fill")
    s.tick({"NSE":10510},buy_qty=40)
    partial = s.step("partial")
    assert partial["results"][key]["remaining"] == 60
    assert partial["counters"][key]["reservations"][partial["slots"][key]["reservation"]].get("net") is None
    s.tick({"NSE":10510},buy_qty=100)
    final = s.step("close")
    assert final == s.step("close")
    net = final["results"][key]["episode_net"]
    assert net > 0
    assert s.step("again")["results"][key]["reason"] == "WIN_TARGET_REACHED"
    account = paper_ledger.audit("example")
    assert len(account["episodes"]) == 2 and account["cash"] == s.capital+loss+net
    assert sum(e["stage"]=="WIN_LOCK" for e in event_store.page()["items"]) == 1


def test_registered_next_session_resets_after_clean_close(monkeypatch):
    from datetime import datetime
    s = prepare(monkeypatch)
    refresh(s)
    s.tick()
    refresh(s)
    s.tick({"AUDUSD":110346})
    assert refresh(s)[0]["wins"] == 1
    tomorrow = int(datetime.fromisoformat("2026-02-05T05:00:00Z").timestamp()*1000)
    s.now = tomorrow
    initial = registry.pinned(s.config.registry_id)["instruments"][0]
    registry.register(registry.Registration(day="2026-02-05",instruments=[
        {k:initial[k] for k in registry.Declaration.model_fields}]))
    renew(s,tomorrow,[110000,110020,110041])
    s.tick({"AUDUSD":110040})
    s.prices = {"AUDUSD":110040}
    row = refresh(s)[0]
    assert row["wins"] == 0 and row["attempts"] == 1 and row["status"] == "RESERVED"
    assert paper_ledger.audit(desk.FX)["cash"] == POLICY["usd_cents"]+291


def test_runtime_logs_sanitized_exceptions_without_secrets(monkeypatch, caplog):
    import asyncio
    import logging
    from research_backend.app import strategy_dispatch

    s = prepare(monkeypatch)
    secret = "SECRET_TOKEN_DO_NOT_LOG_98765"

    def fail_eval(*args, **kwargs):
        raise RuntimeError(f"evaluator failed with {secret}")

    monkeypatch.setattr(strategy_dispatch, "configured", fail_eval)
    with caplog.at_level(logging.ERROR, logger=runtime.__name__):
        runtime.tick(s.owners)

    assert "Paper evaluator failed (RuntimeError)" in caplog.text
    assert secret not in caplog.text

    caplog.clear()

    async def run_monitor():
        worker = runtime.Worker(SimpleNamespace(owners=s.owners))
        stop = asyncio.Event()

        def fail_tick(*args, **kwargs):
            stop.set()
            raise ValueError(f"tick exploded with {secret}")

        monkeypatch.setattr(runtime, "tick", fail_tick)
        await worker._monitor(stop, object())
        assert worker.health == "RECONCILE_REQUIRED"

    with caplog.at_level(logging.ERROR, logger=runtime.__name__):
        asyncio.run(run_monitor())

    assert "Paper worker tick failed (ValueError)" in caplog.text
    assert secret not in caplog.text
