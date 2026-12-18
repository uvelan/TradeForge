"""Synthetic rolling books only. No accounts, network access or remote market data."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from research_backend.app import db
from research_backend.app.markets import acquisition, feature_cache, instrument_registry as registry
from research_backend.app.markets import paper_quotes as quotes, providers, stream_integrity as proof
from research_backend.app.markets import stream_plan, stream_store as streams
from research_backend.app.paper_budget import Blocked

DAY = "2026-02-03"
START = int(datetime(2026, 2, 3, 5, tzinfo=UTC).timestamp()*1000)
SOURCE = "a"*64
OWNER = "b"*32


def fx(symbol):
    return dict(venue="FX", symbol=symbol, provider="MT5", provider_symbol=symbol+".demo",
                tick_size=1, lot_size=100000, quantity_step=1000, settlement="FX_SPOT",
                permitted_use="PAPER", order_types=["MARKET"], publication_delay_ms=0,
                fx_schedule="NEW_YORK_17")


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path/"paper.sqlite3")
    db.initialize()
    ctx = SimpleNamespace(now=START, items=[fx("EURUSD"), fx("GBPUSD")])
    monkeypatch.setattr(providers, "now", lambda: ctx.now)
    for name in ("env", "client", "read"):
        monkeypatch.setattr(providers, name, lambda *a, **kw: pytest.fail("Provider access attempted"))
    yield ctx
    for table in ("market_ticket", "market_ticket_event", "market_capture", "market_quote"):
        assert not db.rows("SELECT * FROM "+table)


def start(ctx, cash=False):
    listings_id = None
    if cash:
        isin = "INE000A01001"
        listings_id = acquisition.register(acquisition.Register(listings=[dict(
            venue="NSE", symbol="TEST", isin=isin, start=DAY, source="https://example.org/notice",
            provider_id="12345")]))["id"]
        ctx.items = [dict(venue="NSE", symbol="TEST", isin=isin, provider="KITE", provider_symbol="12345",
                          tick_size=5, lot_size=1, quantity_step=1, settlement="CASH_T1",
                          permitted_use="PAPER", order_types=["MARKET"], publication_delay_ms=0)]
    ctx.saved = registry.register(registry.Registration(day=DAY, instruments=ctx.items, listings_id=listings_id))
    ctx.plan = stream_plan.change(stream_plan.Change(revision="0"*64, action="START", consent=True,
                                                    registry_id=ctx.saved["id"], follow_dates=True))
    ctx.stream = ctx.plan["groups"][0]["stream_id"]
    ctx.identity = ctx.saved["instruments"][0]["identity"]
    ctx.now += 182000
    ctx.lease = (ctx.stream, OWNER, streams.claim(ctx.stream, OWNER, max_rows=2)["generation"])
    ctx.cursor = 0


def quote(ctx, offset=0, i=0, **changes):
    return dict(identity=ctx.saved["instruments"][i]["identity"], source_id=SOURCE,
                kind="QUOTE", ordinal=0, observed_ms=ctx.now+offset, received_ms=ctx.now+offset,
                bid=100000, ask=100005) | changes


def gap(ctx, offset=0, reason="RECONNECT", **changes):
    return dict(identity=ctx.identity, observed_ms=ctx.now+offset, received_ms=ctx.now+offset,
                ordinal=0, kind="GAP", reason=reason) | changes


def publish(ctx, rows, cursor=None):
    data = streams.append(*ctx.lease, expected_cursor=ctx.cursor, cursor=ctx.now if cursor is None else cursor,
                          rows=rows)
    ctx.cursor = data["cursor"]
    return data


def read(ctx, **options):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        before = conn.total_changes
        result = quotes.read(conn, **(dict(revision=ctx.plan["revision"], identity=ctx.identity,
                                          at=ctx.now) | options))
        assert conn.total_changes == before
        return result


def test_fx_causal_assessment_and_identity_filtered_receipts(desk):
    start(desk)
    rows = [quote(desk, offset, i) for offset in (-181000, -121000, -61000, 0) for i in (0, 1)]
    state = publish(desk, rows)
    point = read(desk, after=2)
    assert point["item"] == desk.saved["instruments"][0]
    assert point["registry_id"] == desk.saved["id"]
    assert point["quote"].transport == "CONNECTED" and point["quote"].bid == 100000
    assert point["assessment"]["ready"] and point["assessment"]["lookback"] == 3
    assert [e["seq"] for e in point["events"]] == [3, 5, 7]
    assert point["events"][-1] == point["row"]
    assert point["pin"] == dict(stream_id=desk.stream, revision=desk.plan["revision"], generation=1,
                                source_id=SOURCE, seq=8, quote_seq=7, cursor=desk.now,
                                checkpoint=state["checkpoint"], published_ms=desk.now)
    assert read(desk)["events"] == read(desk, after=8)["events"] == []
    assert not read(desk, lookback=4)["assessment"]["ready"]


def test_cash_depth_uses_exact_ordinal_and_revision_during_warmup(desk):
    start(desk, cash=True)
    publish(desk, [quote(desk, ordinal=0, buy_qty=9, sell_qty=7),
                   quote(desk, ordinal=1, buy_qty=2, sell_qty=1)])
    first = read(desk)
    assert first["row"]["sell_qty"] == 1 and first["quote"].provider_symbol == "12345"
    assert not first["assessment"]["ready"] and "WARMUP" in first["assessment"]["reasons"]
    publish(desk, [quote(desk, ordinal=1, buy_qty=5, sell_qty=3)])
    mark = read(desk, after=2)
    assert mark["pin"]["quote_seq"] == 3 and mark["row"]["kind"] == "REVISION"
    assert mark["row"]["previous_seq"] == 2 and mark["row"]["sell_qty"] == 3
    publish(desk, [quote(desk, ordinal=2)])
    assert "sell_qty" not in read(desk)["row"]


def test_unresolved_gap_then_recovery_with_explicit_history(desk):
    start(desk)
    publish(desk, [quote(desk, -6), gap(desk, -5), quote(desk, -4, 1)])
    for args in ({}, {"after": 3}, {"after": 0}):
        with pytest.raises(Blocked, match="GAP"):
            read(desk, **args)
    publish(desk, [quote(desk, -3), quote(desk, -5, received_ms=desk.now-2),
                   gap(desk, -1, "NO_TICKS", source_id=SOURCE, start_ms=desk.now-2, end_ms=desk.now-1)])
    point = read(desk, after=1)
    assert [r["seq"] for r in point["events"]] == [2, 4, 5, 6]
    assert point["events"][2]["late"] and point["events"][-1]["reason"] == "NO_TICKS"
    assert point["pin"]["quote_seq"] == 4 and point["quote"].observed_ms == desk.now-3
    assert not point["assessment"]["ready"]


def test_invalid_intermediate_touch_cannot_trigger_a_barrier(desk):
    start(desk, cash=True)
    publish(desk, [quote(desk, -2), quote(desk, -1, bid=90001), quote(desk)])
    with pytest.raises(Blocked, match="OFF_TICK"):
        read(desk, after=1)
    latest = read(desk)
    assert latest["quote"].bid == 100000 and not latest["events"]


def test_new_generation_peer_or_duplicate_does_not_revive_a_previous_book(desk):
    start(desk)
    publish(desk, [quote(desk)])
    streams.release(*desk.lease)
    with pytest.raises(Blocked):
        read(desk)
    desk.lease = (desk.stream, OWNER, streams.claim(desk.stream, OWNER)["generation"])
    publish(desk, [quote(desk), quote(desk, i=1)])
    with pytest.raises(Blocked, match="WAITING_FOR_SOURCE"):
        read(desk)
    desk.now += 50
    publish(desk, [quote(desk)])
    assert read(desk)["pin"]["generation"] == 2
    desk.now += streams.LEASE_MS
    with pytest.raises(Blocked):
        read(desk)


def test_revised_pre_gap_observation_cannot_repair_a_transport_outage(desk):
    start(desk)
    publish(desk, [quote(desk, -3000), gap(desk, -2000, start_ms=desk.now-2000, end_ms=desk.now-1000),
                   quote(desk, -3000, received_ms=desk.now-500, ask=100010)])
    with pytest.raises(Blocked, match="GAP"):
        read(desk)
    publish(desk, [quote(desk)])
    assert read(desk)["pin"]["quote_seq"] == 4


@pytest.mark.parametrize("cash,source", [(False, False), (True, True)])
def test_only_authoritative_mt5_empty_polls_can_follow_a_quote(desk, cash, source):
    start(desk, cash=cash)
    info = {"source_id": SOURCE} if source else {}
    publish(desk, [quote(desk, -3), gap(desk, 0, "NO_TICKS",
                                      start_ms=desk.now-1, end_ms=desk.now, **info)])
    with pytest.raises(Blocked, match="GAP"):
        read(desk)


def test_bounded_resume_has_separate_emergency_mark_path(desk, monkeypatch):
    start(desk)
    publish(desk, [quote(desk, -3), quote(desk, -2, 1), quote(desk, -1, 1)])
    monkeypatch.setattr(quotes, "MAX_EVENTS", 2)
    with pytest.raises(Blocked, match="EVENT_OVERFLOW"):
        read(desk, after=0)
    assert read(desk)["pin"]["quote_seq"] == 1
    assert read(desk, after=1)["events"] == []
    for after in (-1, True, 4):
        with pytest.raises(Blocked, match="INVALID_CURSOR"):
            read(desk, after=after)


@pytest.mark.parametrize("damage", ["clock", "cursor", "stale", "anonymous", "off_tick", "offset", "head"])
def test_bad_books_fail_closed(desk, damage):
    start(desk, cash=True)
    raw = quote(desk)
    if damage == "anonymous":
        raw.pop("source_id")
    if damage == "off_tick":
        raw["bid"] += 1
    publish(desk, [raw], desk.now+1 if damage == "cursor" else None)
    if damage == "stale":
        desk.now += 10001
    if damage in ("offset", "head"):
        key = proof.block_key(desk.stream, 1) if damage == "offset" else feature_cache.PREFIX+desk.stream
        with db.transaction() as conn:
            conn.execute("UPDATE desk_policy SET payload='private-evidence' WHERE key=?", (key,))
    with pytest.raises(Blocked) as error:
        read(desk, at=desk.now+int(damage == "clock"))
    assert "private" not in str(error.value)


def test_replaced_registry_plan_and_wrong_identity_block(desk):
    start(desk)
    publish(desk, [quote(desk)])
    for options in (dict(revision="e"*64), dict(identity="e"*64)):
        with pytest.raises(Blocked):
            read(desk, **options)
    registry.register(registry.Registration(day=DAY, expected_id=desk.saved["id"],
                                             instruments=[fx("EURUSD") | {"provider_symbol": "EURUSD.alt"}]))
    with pytest.raises(Blocked):
        read(desk)
    stream_plan.change(stream_plan.Change(revision=desk.plan["revision"], action="STOP"))
    with pytest.raises(Blocked, match="PLAN_CHANGED"):
        read(desk)


def test_follow_dates_requires_real_registration_for_paper(desk):
    start(desk)
    desk.now += 86400000
    desk.lease = (desk.stream, OWNER, streams.claim(desk.stream, OWNER)["generation"])
    publish(desk, [quote(desk)])
    with pytest.raises(Blocked, match="REGISTRY_REQUIRED"):
        read(desk)
    actual = registry.register(registry.Registration(day="2026-02-04", instruments=desk.items))
    desk.now += 1
    publish(desk, [quote(desk)])
    assert read(desk)["registry_id"] == actual["id"]


def test_bad_evidence_does_not_leak_http_details(desk, monkeypatch):
    start(desk)

    def fail(*_):
        raise HTTPException(409, "private path or credentials")

    monkeypatch.setattr(stream_plan, "read", fail)
    with pytest.raises(Blocked) as error:
        read(desk)
    assert str(error.value) == "BOOK_UNAVAILABLE"
