"""Every price and account here is synthetic. No provider or broker calls."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from research_backend.app import db, paper_session as session, paper_ledger as ledger
from research_backend.app.markets import providers
from research_backend.app.paper_budget import Blocked
from scripts.paper_example import Example, PAIRS, check_bridge


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path/"bridge.db")
    db.initialize()
    for name in ("env","client","read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw:pytest.fail("Unexpected provider access"))
    yield
    for table in ("market_ticket", "market_ticket_event", "desk_forward", "market_quote", "paper_evaluation"):
        assert not db.rows("SELECT * FROM " + table)


def start(monkeypatch, symbols=("NZDUSD",), **options):
    sim = Example(symbols, **options)
    monkeypatch.setattr(providers, "now", lambda:sim.now)
    sim.setup()
    created = session.start(sim.config)
    assert session.start(sim.config) == created == session.latest("example")
    sim.warm()
    return sim


def test_postgres_scenario():
    check_bridge()


def test_four_pairs(monkeypatch):
    s = start(monkeypatch, PAIRS)
    first = s.step("intent")
    assert {item["status"] for item in first["results"].values()} == {"RESERVED"}
    assert len(first["actions"]) == 4
    assert session.latest("example") == s.step("intent") == first
    s.tick(delay=249)
    assert {r["status"] for r in s.step("delay")["results"].values()} == {"WAIT_QUOTE"}
    s.tick(delay=1)
    assert {r["status"] for r in s.step("enter")["results"].values()} == {"OPEN"}
    s.tick()
    assert {r["status"] for r in s.step("hold")["results"].values()} == {"HOLD"}
    s.tick({name:110346 for name in PAIRS})
    assert {r["episode_net"] for r in s.step("targets")["results"].values()} == {291}
    assert ledger.audit("example")["cash"] == s.capital+4*291


@pytest.mark.parametrize("venue", ["NSE","BSE"])
def test_mixed_cash(monkeypatch,venue):
    s = start(monkeypatch, ("EURUSD",venue))
    key = s.ids[venue]
    receipt = s.step("reserve")["results"]
    assert receipt[key]["status"] == "RESERVED", receipt
    s.tick()
    opened = s.step("buy")["results"][key]
    assert opened["status"] == "OPEN", opened
    s.tick({venue:10510})
    closed = s.step("sell")["results"][key]
    assert closed["status"] == "CLOSED", closed
    buy, sell = (430,711) if venue == "NSE" else (438,719)
    assert sum(opened["costs"].values()) == buy
    assert sum(closed["costs"].values()) == sell
    assert ledger.audit("example")["native_net"]["INR"] == closed["episode_net"] == 29500-buy-sell
    assert ledger.audit("example")["cash"] == s.capital - 4 + (-buy)//83 + (29500-sell)//83


def test_duplicate_fill_and_close_after_restart(monkeypatch):
    s = start(monkeypatch, short=True)
    key = s.ids["NZDUSD"]
    first = s.step("intent")
    assert first["results"][key]["direction"] == "SELL"
    s.tick()
    with ThreadPoolExecutor(4) as workers:
        deliveries = list(workers.map(lambda _:s.step("fill"), range(4)))
    assert deliveries == [deliveries[0]]*4
    assert deliveries[0]["previous"] == first["receipt"]
    assert ledger.snapshot("example")["revision"] == 3
    with pytest.raises(Blocked,match="COMMAND_CONFLICT"):
        s.step("fill",flatten=True)
    s.tick({"NZDUSD":109654})
    close = s.step("close")
    assert close["results"][key]["episode_net"] == 291
    assert close == s.step("close")
    assert s.step("another")["results"][key]["reason"] == "ATTEMPT_LIMIT"
    assert ledger.audit("example")["revision"] == 4


def test_mt5_entry_burst_latches_first_touch_after_fill(monkeypatch):
    s = start(monkeypatch, short=True)
    key = s.ids["NZDUSD"]
    assert s.step("reserve")["results"][key]["status"] == "RESERVED"
    s.now += 1000
    s.append([(s.now-751, {"NZDUSD": 110100}), (s.now-750, s.prices),
              (s.now-500, {"NZDUSD": 110100}), (s.now, s.prices)])
    opened = s.step("burst")
    assert opened["results"][key]["status"] == "OPEN"
    assert opened["slots"][key]["exit"] == "STOP"
    assert s.step("close")["results"][key]["trigger"] == "STOP"
    assert len(ledger.audit("example")["episodes"]) == 1


def test_mt5_tied_ticks_use_source_ordinal(monkeypatch):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick(delay=250)
    s.append([(s.now, {"NZDUSD": 110031})], ordinal=1)
    opened = s.step("tie")
    assert opened["results"][key]["status"] == "OPEN"
    assert opened["actions"][0]["data"]["price"] == 110046


def test_mt5_missing_first_ordinal_stays_blocked(monkeypatch):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick(ordinal=1)
    s.tick()
    assert s.step("missing")["results"][key]["reason"] == "MISSED_FIRST_QUOTE"


@pytest.mark.parametrize("case,reason", [
    ("wide", "SPREAD_LIMIT"), ("adverse", "RISK_INCREASE"), ("old", "STALE"),
])
def test_mt5_entry_never_falls_through_to_better_tick(monkeypatch, case, reason):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick({"NZDUSD": 110045 if case == "adverse" else 110040},
           ask=110055 if case == "wide" else 110050 if case == "adverse" else 110045)
    s.tick(delay=10001 if case == "old" else 500)
    assert s.step("burst")["results"][key]["reason"] == reason
    state = ledger.audit("example")
    assert not state["pending"] and not state["positions"]


def test_intervening_touch_and_same_clock_latch(monkeypatch):
    from research_backend.app import event_store
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    s.step("open")
    s.append([(s.now,{"NZDUSD":109910})],ordinal=1)
    result = s.step("latch")["results"][key]
    assert result == dict(status="EXIT_WAIT",reason="STOP")
    s.step("still_waiting")
    waits = [e for e in event_store.page()["items"] if e["stage"] == "PAPER_EXIT_WAIT"]
    assert len(waits) == 1 and waits[0]["reason"] == "STOP" and waits[0]["severity"] == "CRITICAL"
    s.tick()
    closed = s.step("protection")["results"][key]
    assert closed["trigger"] == "STOP" and closed["episode_net"] == -15


def test_depth_cannot_be_reused_and_unsettled_costs_are_visible(monkeypatch):
    s = start(monkeypatch, ["NSE"])
    key = s.ids["NSE"]
    s.step("reserve")
    s.tick()
    s.step("open")
    s.tick({"NSE":10000},buy_qty=30)
    partial = s.step("stop",convert=False)["results"][key]
    assert partial["remaining"] == 70 and partial["trigger"] == "STOP"
    s.tick({"NSE":10000},buy_qty=30)
    assert s.step("retry",convert=False)["results"][key]["blocked"] == "INSUFFICIENT_DEPTH"
    assert ledger.audit("example")["unsettled"]
    s.tick({"NSE":10000},buy_qty=100)
    assert s.step("finish")["results"][key]["status"] == "CLOSED"
    assert not ledger.audit("example")["unsettled"]


@pytest.mark.parametrize("case,reason", [
    ("burst","MISSED_FIRST_QUOTE"),("risk","RISK_INCREASE"),("expire","EXPIRED"),
    ("depth","INSUFFICIENT_DEPTH"),("spread","SPREAD_LIMIT"),("flatten","FLATTEN"),
    ("stale","STALE"), ("mapping","PLAN_CHANGED")])
def test_unfilled_releases_capacity(monkeypatch, case, reason):
    s = start(monkeypatch, ["NSE"])
    key = s.ids["NSE"]
    s.step("reserve")
    if case == "burst":
        s.now += 1000
        s.append([(s.now-500,s.prices),(s.now,s.prices)])
    elif case == "risk":
        s.tick({"NSE":10205})
    elif case == "expire":
        s.tick(delay=30000)
    elif case == "spread":
        s.tick(ask=10300)
    elif case == "stale":
        s.now += 10001
    elif case == "mapping":
        from research_backend.app.markets import stream_plan
        stream_plan.change(stream_plan.Change(action="STOP",revision=s.config.revision))
    else:
        s.tick(sell_qty=99)
    result = s.step("later",flatten=case=="flatten")["results"][key]
    assert result["reason"] == reason
    state = ledger.audit("example")
    assert not state["pending"] and not state["positions"] and not state["risk_held"]


def empty_poll(s, delay=2000, *, symbol="NZDUSD", skip=0):
    from research_backend.app.markets import stream_store
    stream = s.groups[0]["stream_id"]
    generation, cursor = s.books[stream]
    s.now += delay
    row = dict(identity=s.ids[symbol], source_id="a"*64, kind="GAP", reason="NO_TICKS",
               ordinal=0, observed_ms=cursor+skip, received_ms=s.now,
               start_ms=cursor+skip, end_ms=s.now)
    stream_store.append(stream, "1"*32, generation, expected_cursor=cursor, cursor=s.now, rows=[row])
    s.books[stream] = generation, s.now


def test_verified_empty_polls_hold_then_resume_protection(monkeypatch):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    opened = s.step("open")
    for i in range(8):
        empty_poll(s)
        cut = s.step(f"quiet{i}")
        assert cut["results"][key]["status"] == "HOLD"
        assert not cut["slots"][key]["exit"] and not cut["actions"]
    assert cut["results"][key]["reason"] == "NO_TICKS"
    assert cut["head"] == opened["head"]
    s.tick()
    assert s.step("return")["results"][key] == {"status":"HOLD"}
    s.tick({"NZDUSD":109946})
    assert s.step("stop")["results"][key]["trigger"] == "STOP"
    assert len(ledger.audit("example")["episodes"]) == 1


@pytest.mark.parametrize("case", ["stop", "target", "flatten"])
def test_quiet_market_latches_exit_without_stale_fill(monkeypatch, case):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    s.step("open")
    if case != "flatten":
        s.tick({"NZDUSD":109946 if case == "stop" else 110346})
    empty_poll(s, 10001)
    cut = s.step("quiet", flatten=case=="flatten")
    assert cut["results"][key] == dict(status="EXIT_WAIT", reason=case.upper())
    assert not cut["actions"]
    s.tick()
    result = s.step("return")["results"][key]
    assert result["status"] == "CLOSED" and result["trigger"] == case.upper()


@pytest.mark.parametrize("case", ["hole", "stalled", "pending"])
def test_empty_poll_is_not_a_price_or_unverified_coverage(monkeypatch, case):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    if case != "pending":
        s.tick()
        s.step("open")
    empty_poll(s, 10001, skip=int(case == "hole"))
    if case == "stalled":
        s.now += 10001
    cut = s.step("stale")
    assert cut["results"][key]["status"] == ("CANCELLED" if case == "pending" else "UNPRICED")
    assert cut["results"][key]["reason"] == "STALE"


def test_unprice_then_recover(monkeypatch):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    s.step("open")
    s.now += 10001
    assert s.step("lost")["results"][key]["status"] == "UNPRICED"
    assert next(iter(ledger.audit("example")["positions"].values()))["unpriced"]
    s.tick()
    assert s.step("recover")["results"][key]["trigger"] == "UNRESOLVED"


@pytest.mark.parametrize("ticks", [1, 2])
def test_fx_adverse_tick_cannot_increase_reserved_risk(monkeypatch, ticks):
    s = start(monkeypatch)
    key = s.ids["NZDUSD"]
    assert s.step("reserve")["results"][key]["status"] == "RESERVED"
    before = ledger.audit("example")
    s.tick({"NZDUSD": s.prices["NZDUSD"] + ticks})
    assert s.step("adverse")["results"][key]["reason"] == "RISK_INCREASE"
    after = ledger.audit("example")
    assert before["account"] == after["account"]
    assert not after["positions"] and not after["pending"] and not after["risk_held"]


@pytest.mark.parametrize("short", [False, True])
def test_fx_unpriced_exit_cannot_execute_on_pre_loss_catchup(monkeypatch, short):
    s = start(monkeypatch, short=short)
    key = s.ids["NZDUSD"]
    s.step("reserve")
    s.tick()
    assert s.step("entry")["results"][key]["status"] == "OPEN"
    s.now += 10001
    assert s.step("lost")["results"][key]["status"] == "UNPRICED"
    # Recently received history can still predate the decision to exit.
    before_loss = s.now - 1
    s.now += 500
    s.append([(before_loss, s.prices)], received_ms=s.now)
    cut = s.step("backlog")
    assert cut["results"][key]["status"] == "EXIT_WAIT"
    assert not cut["actions"]
    s.tick()
    assert s.step("fresh")["results"][key]["status"] == "CLOSED"
    assert len(ledger.audit("example")["episodes"]) == 1


def test_registry_members_do_not_automatically_get_a_slot(monkeypatch):
    s = start(monkeypatch, PAIRS, active=["AUDUSD"], rr=30000)
    assert list(s.step("only")["results"]) == [s.ids["AUDUSD"]]
    assert session.latest("example")["results"][s.ids["AUDUSD"]]["reason"] == "AFTER_COST_RR"
    assert not ledger.audit("example")["pending"]


def test_owned_pool_and_tampered_head(monkeypatch):
    from fastapi import HTTPException
    from research_backend.app.markets import tape
    from research_backend.app.markets.contracts import digest
    s = start(monkeypatch)
    s.step("one")
    kind = session.PREFIX+"example"
    with db.transaction() as conn:
        with pytest.raises(HTTPException,match="Report unavailable"):
            tape.read_report(conn,digest([kind,"one"]))
        conn.execute("DELETE FROM desk_policy WHERE key=?", (kind,))
    with pytest.raises(Blocked,match="PAPER_HEAD_MISMATCH"):
        s.step("two")
    with pytest.raises(ValueError,match="belongs to a paper session"):
        ledger.create(s.config.account)


def test_cash_reference_guard_and_valuation(monkeypatch):
    from research_backend.app.markets.portfolio import Tariff
    s = Example(["NSE"])
    monkeypatch.setattr(providers, "now", lambda:s.now)
    s.setup()
    costs = dict(start="2026-01-01", end="2026-12-31", venue="NSE", cap=2000,
                 brokerage=3000, exchange=307, sebi=10, stamp=300, stt=2500, gst=18)
    lane = s.config.lanes[0]
    lane.tariff = Tariff(reference="https://example.org/?session=synthetic", **costs)
    with pytest.raises(Blocked,match="TARIFF_REFERENCE"):
        session.start(s.config)
    lane.tariff = Tariff(reference="https://example.org/rates", **dict(costs,end="2026-01-31"))
    with pytest.raises(Blocked,match="TARIFF_DATE"):
        session.start(s.config)
    lane.tariff = Tariff(reference="https://example.org/rates", **costs)
    session.start(s.config)
    s.warm()
    assert s.step("no_rate",convert=False)["results"][s.ids["NSE"]]["reason"] == "MISSING_CONVERSION"


def test_bad_intermediate_touch_requires_protective_close(monkeypatch):
    s = start(monkeypatch, ["BSE"])
    key = s.ids["BSE"]
    s.step("reserve")
    s.tick()
    s.step("open")
    s.now += 1000
    s.append([(s.now-500,{"BSE":10201}),(s.now,s.prices)])
    result = s.step("protect")["results"][key]
    assert result["trigger"] == "OFF_TICK" and result["status"] == "CLOSED"


def test_shared_cash_exhaustion_and_exit_before_pending(monkeypatch):
    s = start(monkeypatch, PAIRS, capital=150000)
    decision = s.step("reserve")
    rows = list(decision["results"].values())
    assert [row["status"] for row in rows].count("RESERVED") == 1
    assert [row.get("reason") for row in rows].count("CAPITAL_LIMIT") == 3
    s.tick()
    s.step("enter")
    s.tick()
    receipt = s.step("exit", flatten=True)
    assert receipt["actions"][0]["result"]["status"] == "CLOSED"
    assert not ledger.audit("example")["positions"]
