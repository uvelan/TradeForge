"""Synthetic internal paper accounting. No real prices, accounts or provider access."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sqlite3

import pytest

from research_backend.app import db, paper_ledger as p
from research_backend.app.markets import acquisition, calendar, eligibility, instrument_registry as registry
from research_backend.app.markets import providers, store

DAY = "2026-02-03"
ISIN = "INE000A01001"
ID = "trial"


def fx(pair):
    return dict(venue="FX", symbol=pair, provider="MT5", provider_symbol=pair + ".demo", tick_size=1,
                lot_size=100000, quantity_step=1000, settlement="FX_SPOT", permitted_use="PAPER",
                order_types=["MARKET"], publication_delay_ms=0, fx_schedule="NEW_YORK_17")


def cash(venue):
    return dict(venue=venue, symbol="TEST", isin=ISIN, provider="UPSTOX", provider_symbol=venue+"_EQ|"+ISIN,
                tick_size=5, lot_size=1, quantity_step=1, settlement="CASH_T1",
                permitted_use="PAPER", order_types=["MARKET"], publication_delay_ms=0)


class Fixture:
    stamp = int(datetime.fromisoformat(DAY+"T05:00:00Z").timestamp()*1000)

    def create(self, **kwargs):
        spec = dict(portfolio=ID, currency="USD", capital=500000, risk_limit=10000) | kwargs
        return p.create(p.Account(**spec))

    def rate(self, **kwargs):
        return p.Conversion(**(dict(evidence="a"*64, inr_numerator=83, usd_denominator=1,
                                    observed_ms=self.stamp, received_ms=self.stamp) | kwargs))

    def quote(self, index=0, bid=None, ask=None, **kwargs):
        entry = self.receipt["instruments"][index]
        mapping = {k: entry[k] for k in ("identity", "provider", "provider_symbol", "mapping_version")}
        return eligibility.Quote(**(mapping | dict(
            observed_ms=self.stamp, received_ms=self.stamp, transport="CONNECTED",
            bid=bid if bid is not None else (99999 if index < 2 else 9995),
            ask=ask if ask is not None else (100000 if index < 2 else 10000)) | kwargs))

    def proposal(self, index=0, **kwargs):
        initial = dict(registry_id=self.receipt["id"], quote=self.quote(index), side="BUY",
                       quantity=1000 if index < 2 else 10, stop=99000 if index < 2 else 9900,
                       target=102000 if index < 2 else 10200, fee_per_side=10,
                       slippage=0, expires_ms=self.stamp+60000)
        return p.Proposal(**(initial | kwargs))

    def execution(self, order, index=0, **kwargs):
        return p.Fill(**(dict(reservation=order["reservation"], action="ENTRY",
                              fill_id="fill", quote=self.quote(index), quantity=1000 if index < 2 else 10,
                              price=100000 if index < 2 else 10000, fee=10) | kwargs))


@pytest.fixture
def sim(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path/"local.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    s = Fixture()
    for attr in ("env", "client", "read"):
        monkeypatch.setattr(providers, attr, lambda *a, **k: pytest.fail("Unexpected provider access"))
    monkeypatch.setattr(providers, "now", lambda: s.stamp)
    calendar.save(calendar.Override(venue="BSE", day=DAY, closed=False, reference="synthetic"))
    register = acquisition.register(acquisition.Register(listings=[
        dict(venue=venue, symbol="TEST", isin=ISIN, start=DAY, source="https://example.org/test")
        for venue in ("NSE", "BSE")]))
    s.entries = [fx("EURUSD"), fx("GBPUSD"), cash("NSE"), cash("BSE")]
    s.receipt = registry.register(registry.Registration(
        day=DAY, listings_id=register["id"], instruments=s.entries))
    yield s
    for table in ("market_ticket", "market_ticket_event", "desk_forward", "market_quote", "paper_evaluation"):
        assert not db.rows("SELECT * FROM " + table)


def test_atomic_last_capital_and_duplicate_retries(sim):
    first = sim.create(capital=150000)
    assert first == sim.create(capital=150000)
    with pytest.raises(ValueError, match="Conflicting"):
        sim.create(capital=300000)
    requests = [sim.proposal(i) for i in range(2)]
    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(lambda i: p.reserve(ID, f"r{i%2}", requests[i%2]), range(8)))
    assert outcomes[:2] * 4 == outcomes
    assert sorted(o["status"] for o in outcomes[:2]) == ["REJECTED", "RESERVED"]
    assert all(o["lesson_id"] == "paper.reservations.v1" and o["order_authority"] is False
               and o["explanation"].endswith("#reading-a-receipt") for o in outcomes)
    assert next(o["reason"] for o in outcomes if o["status"] == "REJECTED") == "CAPITAL_LIMIT"
    with pytest.raises(ValueError, match="Conflicting"):
        p.reserve(ID, "r0", requests[1])
    state = p.snapshot(ID)
    assert state["revision"] == 3 and state["cash"] == 150000
    assert len(state["pending"]) == 1 and not state["positions"]
    assert state["capital_held"] == 100011 and state["risk_held"] == 1020
    assert p.audit(ID) == state


def test_episode_partial_fills_costs_and_duplicate_close(sim):
    sim.create()
    order = p.reserve(ID, "order", sim.proposal(quantity=2000))
    assert order["planned_rr_bps"] == 20000 and order["effective_rr_bps"] == 3980*10000//2020
    assert p.fill(ID, "too-early", sim.execution(order, fill_id="early"))["reason"] == "SAME_BATCH"
    sim.stamp += 1
    first = sim.execution(order, fee=5)
    assert p.fill(ID, "open", first)["cash_delta"] == -5
    assert p.fill(ID, "open-retry", first) == p.fill(ID, "open", first)
    with pytest.raises(ValueError, match="Conflicting"):
        p.cancel(ID, "open-retry", order["reservation"])
    state = p.snapshot(ID)
    assert state["cash"] == 499995 and state["risk_held"] == 2015
    assert len(state["pending"]) == len(state["positions"]) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        p.fill(ID, "bad", sim.execution(order, fee=6))
    sim.stamp += 1
    p.fill(ID, "add", sim.execution(order, fill_id="additional", fee=5))
    assert not p.snapshot(ID)["pending"]
    sim.stamp += 1
    reduce = sim.execution(order, fill_id="partial", action="EXIT",
                           quote=sim.quote(bid=100500, ask=100501), price=100500, fee=6)
    assert p.fill(ID, "reduce", reduce)["native_delta"] == 494
    state = p.audit(ID)
    assert not state["episodes"] and state["cash"] == 500484 and state["risk_held"] == 1010
    sim.stamp += 1
    close = sim.execution(order, fill_id="last", action="EXIT",
                          quote=sim.quote(bid=100800, ask=100801), price=100800, fee=7)
    with ThreadPoolExecutor(3) as pool:
        receipts = list(pool.map(lambda i: p.fill(ID, "exit"+str(i), close), range(3)))
    assert receipts[0] == receipts[1] == receipts[2]
    assert receipts[0]["episode_net"] == 1300 - 5 - 5 - 6 - 7
    state = p.audit(ID)
    assert state["cash"] == 501277 and state["native_net"]["USD"] == 1277
    assert state["risk_held"] == state["capital_held"] == 0
    assert len(state["episodes"]) == 1 and state["episodes"][0]["native_net"] == 1277


def test_cash_whole_shares_cross_listing_and_protective_exit(sim):
    sim.create(currency="INR", issuers={ISIN: "issuer"}, issuer_caps={"issuer": 150000})
    order = p.reserve(ID, "nse", sim.proposal(2))
    assert p.reserve(ID, "bse", sim.proposal(3))["reason"] == "ISSUER_LIMIT"
    sim.stamp += 100
    p.fill(ID, "entry", sim.execution(order, 2))
    assert p.snapshot(ID)["cash"] == 499990
    assert p.unprice(ID, "unprice", order["reservation"])["status"] == "UNPRICED"
    assert p.reserve(ID, "extra", sim.proposal(3))["reason"] == "UNPRICED"
    sim.stamp += 10
    exit_ = sim.execution(order, 2, action="EXIT", fill_id="exit", price=9700,
                          quote=sim.quote(2, 9700, 9705), fee=13)
    assert p.fill(ID, "protect", exit_)["episode_net"] == -3023
    assert p.audit(ID)["cash"] == 496977


def test_mixed_currency_conversion_remainder_and_unpriced_exit(sim):
    sim.create()
    assert p.reserve(ID, "unconverted", sim.proposal(2))["reason"] == "MISSING_CONVERSION"
    old = sim.rate(observed_ms=sim.stamp-10001)
    assert p.reserve(ID, "stale", sim.proposal(2, conversion=old))["reason"] == "STALE_CONVERSION"
    p.reserve(ID, "fx", sim.proposal())
    order = p.reserve(ID, "nse", sim.proposal(2, conversion=sim.rate()))
    assert p.snapshot(ID)["capital_held"] == 100011 + (100000+82)//83 + 1
    sim.stamp += 10
    p.fill(ID, "entry", sim.execution(order, 2, conversion=sim.rate()))
    assert p.snapshot(ID)["cash"] == 499999
    sim.stamp += 10
    close = sim.execution(order, 2, action="EXIT", fill_id="reduce",
                          quote=sim.quote(2, 10100, 10105), price=10100)
    assert p.fill(ID, "exit", close)["cash_delta"] is None
    assert p.snapshot(ID)["unsettled"]
    assert p.reserve(ID, "locked", sim.proposal(1))["reason"] == "UNSETTLED_BALANCE"
    assert p.settle(ID, "settle", sim.rate())["cash_delta"] == 990//83
    assert p.audit(ID)["cash"] == 499999 + 990//83


def test_replaced_registration_does_not_reprice_frozen_exits_or_mutate_replay(sim):
    sim.create()
    order = p.reserve(ID, "order", sim.proposal())
    sim.stamp += 100
    p.fill(ID, "open", sim.execution(order))
    frozen = p.snapshot(ID)
    sim.entries[0].update(provider_symbol="EURUSD.alt")
    registry.register(registry.Registration(day=DAY, listings_id=sim.receipt["listings_id"],
                                           expected_id=sim.receipt["id"], instruments=sim.entries))
    assert p.audit(ID) == frozen
    assert p.reserve(ID, "obsolete", sim.proposal(1))["reason"] == "REGISTRY_REPLACED"
    sim.stamp += 50
    execution = sim.execution(order, fill_id="exit", action="EXIT", price=99999)
    assert p.fill(ID, "exit", execution)["status"] == "CLOSED"


def test_expiry_cancellation_and_risk_recheck(sim):
    sim.create()
    order = p.reserve(ID, "first", sim.proposal())
    key = order["reservation"]
    assert p.expire(ID, "early", key)["reason"] == "NOT_EXPIRED"
    assert p.reserve(ID, "duplicate", sim.proposal())["reason"] == "INSTRUMENT_BUSY"
    sim.stamp += 1
    worse = sim.execution(order, quote=sim.quote(0, 100099, 100100), price=100100)
    assert p.fill(ID, "worse", worse)["reason"] == "RISK_INCREASE"
    assert p.cancel(ID, "cancel", key)["status"] == "CANCELLED"
    assert p.snapshot(ID)["capital_held"] == 0
    second = p.reserve(ID, "second", sim.proposal())
    sim.stamp += 60000
    assert p.fill(ID, "late", sim.execution(second, fill_id="expired"))["reason"] == "EXPIRED"
    assert p.expire(ID, "expiry", second["reservation"])["status"] == "EXPIRED"
    assert p.audit(ID)["risk_held"] == 0


@pytest.mark.parametrize("limits,reason", [
    (dict(min_rr_bps=20000), "AFTER_COST_RR"), (dict(order_risk_limit=1019), "ORDER_RISK_LIMIT"),
    (dict(daily_loss_limit=1019), "DAILY_LOSS_LIMIT"), (dict(drawdown_limit=1019), "DRAWDOWN_LIMIT"),
    (dict(currency_caps={"EUR": 100001}), "UNKNOWN_CURRENCY"),
    (dict(group_caps={"majors": 200000}), "UNKNOWN_GROUP"),
])
def test_budget_gates(sim, limits, reason):
    sim.create(**limits)
    assert p.reserve(ID, "attempt", sim.proposal())["reason"] == reason
    assert p.snapshot(ID)["risk_held"] == 0


def test_head_or_command_failure_rolls_back_both_entries(sim):
    sim.create()
    before = p.snapshot(ID)
    with db.transaction() as conn:
        conn.execute("""CREATE TRIGGER fail_fixture BEFORE INSERT ON desk_policy
                     BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        p.reserve(ID, "first", sim.proposal())
    assert p.snapshot(ID) == before
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload='changed' WHERE key=?", (p.KIND+ID,))
    with pytest.raises(ValueError, match="head"):
        p.audit(ID)


def test_separately_rounded_postings_and_partial_costs(sim):
    sim.create()
    tiny = sim.proposal(2, quantity=1, stop=9990, target=10020, fee_per_side=1, conversion=sim.rate())
    assert p.reserve(ID, "tiny", tiny)["reason"] == "AFTER_COST_RR"
    original = sim.proposal(quantity=2000, fee_per_side=200, target=101500)
    order = p.reserve(ID, "fx", original)
    assert order["reward"] == 2600 and order["risk"] == 2400
    sim.stamp += 1
    partial = sim.execution(order, quantity=1000, fee=200)
    assert p.fill(ID, "partial", partial)["reason"] == "AFTER_COST_RR"
    assert not p.snapshot(ID)["positions"] and p.snapshot(ID)["risk_held"] == 2400


def test_stale_and_out_of_session_exits_cannot_release_capital(sim):
    sim.create(currency="INR")
    order = p.reserve(ID, "order", sim.proposal(2))
    sim.stamp += 1
    assert p.fill(ID, "entry", sim.execution(order, 2))["status"] == "OPEN"
    sim.stamp += 1
    old = sim.execution(order, 2, fill_id="stale", action="EXIT", price=9995)
    sim.stamp += 10_001
    assert p.fill(ID, "late", old)["reason"] == "STALE"
    sim.stamp = int(datetime.fromisoformat(DAY+"T10:00:00Z").timestamp()*1000)
    closed = sim.execution(order, 2, fill_id="time", action="EXIT", price=9995)
    assert p.fill(ID, "time", closed)["reason"] == "OUTSIDE_SESSION"
    assert p.snapshot(ID)["capital_held"] == 100000
    assert not p.snapshot(ID)["episodes"]


def test_short_slippage_and_margin_are_not_charged_twice(sim):
    sim.create(leverage=10)
    order = p.reserve(ID, "short", sim.proposal(side="SELL", stop=101000, target=98000, slippage=2))
    assert order["entry"] == 99997 and order["risk"] == 1025
    assert p.snapshot(ID)["capital_held"] == 10013
    sim.stamp += 1
    opening = sim.execution(order, price=99997)
    assert p.fill(ID, "open", opening)["cash_delta"] == -10
    sim.stamp += 1
    close = sim.execution(order, fill_id="buy", action="EXIT",
                          quote=sim.quote(0, 98999, 99000), price=99002)
    assert p.fill(ID, "exit", close)["episode_net"] == 975
    assert p.audit(ID)["cash"] == 500975


def test_pending_marks_reprice_reservations_and_fence_out_of_order_effects(sim):
    sim.create(capital=210000)
    first = p.reserve(ID, "first", sim.proposal())
    sim.stamp += 100
    mark = sim.quote(0, 119999, 120000)
    assert p.reserve(ID, "insufficient", sim.proposal(1, marks=[mark]))["reason"] == "CAPITAL_LIMIT"
    mark = sim.quote(0, 100999, 101000, observed_ms=sim.stamp-50)
    assert p.reserve(ID, "second", sim.proposal(1, marks=[mark]))["status"] == "RESERVED"
    assert p.audit(ID)["capital_held"] == 201021
    late = sim.quote(0, observed_ms=sim.stamp-60)
    assert p.fill(ID, "late", sim.execution(first, quote=late))["reason"] == "OUT_OF_ORDER_FILL"
    conflicting = sim.quote(0, observed_ms=mark.observed_ms)
    conflict = sim.execution(first, quote=conflicting, fill_id="conflict")
    assert p.fill(ID, "conflict", conflict)["reason"] == "AMBIGUOUS_BOOK"
    old_receipt = sim.quote(0, observed_ms=sim.stamp-10, received_ms=sim.stamp-5)
    execution = sim.execution(first, quote=old_receipt, fill_id="late-receipt")
    assert p.fill(ID, "receipt", execution)["reason"] == "OUT_OF_ORDER_FILL"


def test_splitting_an_adverse_fill_cannot_bypass_reserved_risk(sim):
    sim.create()
    order = p.reserve(ID, "order", sim.proposal(quantity=2000))
    sim.stamp += 1
    larger = sim.execution(order, quote=sim.quote(0, 100099, 100100), price=100100, fee=5)
    assert p.fill(ID, "slice", larger)["reason"] == "RISK_INCREASE"
    assert p.snapshot(ID)["risk_held"] == 2020 and not p.snapshot(ID)["positions"]


def test_split_currency_debits_cannot_consume_more_than_the_original_hold(sim):
    sim.create()
    order = p.reserve(ID, "cash", sim.proposal(2, quantity=2, target=10400, fee_per_side=2,
                                               conversion=sim.rate()))
    assert order["risk"] == 4
    sim.stamp += 1
    partial = sim.execution(order, 2, quantity=1, fee=1, conversion=sim.rate())
    assert p.fill(ID, "partial", partial)["reason"] == "RISK_INCREASE"
    whole = sim.execution(order, 2, quantity=2, fee=2, conversion=sim.rate(), fill_id="whole")
    assert p.fill(ID, "whole", whole)["cash_delta"] == -1
    assert p.snapshot(ID)["risk_held"] == 3


def test_loss_stale_quote_and_alternate_pool_are_independent(sim):
    sim.create(daily_loss_limit=1500)
    sim.create(portfolio="other")
    order = p.reserve(ID, "first", sim.proposal())
    sim.stamp += 1
    assert p.fill(ID, "open", sim.execution(order))["status"] == "OPEN"
    sim.stamp += 10_001
    assert p.reserve(ID, "stale", sim.proposal(1))["reason"] == "STALE"
    execution = sim.execution(order, fill_id="stop", action="EXIT", price=99000,
                              quote=sim.quote(0, 99000, 99001))
    assert p.fill(ID, "exit", execution)["episode_net"] == -1020
    assert p.reserve(ID, "second", sim.proposal(1))["reason"] == "DAILY_LOSS_LIMIT"
    assert p.reserve("other", "first", sim.proposal(1))["status"] == "RESERVED"
    assert p.audit("other")["cash"] == 500000 and p.audit(ID)["cash"] == 498980


def test_calendar_recheck_and_missing_issuer_are_independent_of_fx(sim):
    sim.create(currency="INR", capital=10000000, risk_limit=100000, issuer_caps={"issuer": 1000000})
    assert p.reserve(ID, "no-issuer", sim.proposal(2))["reason"] == "UNKNOWN_ISSUER"
    calendar.save(calendar.Override(venue="BSE", day=DAY, closed=True, reference="synthetic closure"))
    assert p.reserve(ID, "changed", sim.proposal(3))["reason"] == "CALENDAR_CHANGED"
    assert p.reserve(ID, "fx", sim.proposal(0, conversion=sim.rate()))["status"] == "RESERVED"
