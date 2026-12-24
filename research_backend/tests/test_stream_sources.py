"""Rolling adapter contracts. All terminals, provider credentials and network traffic are synthetic."""
import asyncio
from contextlib import aclosing, asynccontextmanager
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException
import pytest

from research_backend.app import recording_source, tick_history
from research_backend.app.markets import providers, sources, stream, stream_sources as adapter, stream_ticks
from research_backend.app.markets.contracts import digest
from tradeforge.market import MT5_LOCK

START = 1_770_000_000_000
FEED = next(k for k in tick_history.SESSION_ZONES if k.startswith("mt5-"))
ISIN = "INE000A01001"


@pytest.fixture(autouse=True)
def guards(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected provider, credential or native terminal access")
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    for obj, keys in (
        (providers, ("client", "env", "read", "get", "snapshot", "instruments")),
        (sources, ("fetch",)), (stream, ("connect",)), (stream_ticks, ("_launch",)),
        (tick_history, ("terminal_feed",)),
    ):
        for key in keys:
            monkeypatch.setattr(obj, key, forbidden)
    monkeypatch.setattr(providers, "now", lambda: START + 60_000)


def item(provider="MT5", venue="FX", symbol="EURUSD", isin=None, **changes):
    alias = {"MT5": symbol + ".a", "UPSTOX": venue + "_EQ|" + str(isin),
             "KITE": "123", "OANDA_PRACTICE": "EUR_USD"}[provider]
    cash = venue != "FX"
    return dict(venue=venue, symbol=symbol, provider=provider, provider_symbol=alias, isin=isin,
                tick_size=5 if cash else 1, lot_size=1 if cash else 100000, quantity_step=1 if cash else 1000,
                settlement="CASH_T1" if cash else "FX_SPOT", order_types=["LIMIT"], permitted_use="PAPER",
                publication_delay_ms=0, scale=100 if cash else 100000, identity=digest([venue, isin or symbol])) | changes


def tick(ms=29_999, symbol="EURUSD.a", received=50_000, ordinal=0, bid=1.11234):
    return tick_history.Tick(symbol, START+ms, START+ms+7200000, START+received, ordinal,
                             bid, 1.11245, 0., 7, 7., 6)


def one(items, cursor=0, expected=None):
    async def pull():
        async with aclosing(adapter.batches(items, cursor, START, expected_source=expected)) as feed:
            return await anext(feed)
    return asyncio.run(pull())


def test_live_terminal_recovers_delayed_high_without_backdating(monkeypatch):
    # A terminal can initially return no ticks across several polls. A quote
    # published five seconds late still belongs to the original candle.
    delayed = tick(ms=54_000, received=60_000, bid=1.11236)

    async def read(items, start, end, *args, **kwargs):
        assert START <= start < end <= START+60_000
        return FEED, [delayed] if start <= delayed.market_utc_ms < end else []

    monkeypatch.setattr(stream_ticks, "read", read)
    end, rows = one([item()], START+58_000)
    assert end == START+60_000
    assert [r["kind"] for r in rows] == ["QUOTE", "GAP"]
    assert rows[0]["observed_ms"] == START+54_000 and rows[0]["received_ms"] == end
    assert rows[0]["bid"] == 111236
    assert rows[1]["reason"] == "NO_TICKS" and rows[1]["start_ms"] == START+58_000


def test_tick_order_overlap_and_late_revision(monkeypatch):
    members = [item(), item(symbol="GBPUSD")]
    observed = [tick(), tick(ordinal=1), tick(29_997, symbol="GBPUSD.a", received=50_001)]
    revised = [tick(received=59_000), tick(ordinal=1, received=59_000, bid=1.11233),
               tick(ms=29_998, received=59_000), tick(ms=31_100, received=59_001, symbol="GBPUSD.a")]
    request = AsyncMock(side_effect=[(FEED, list(reversed(observed))), (FEED, revised)])
    monkeypatch.setattr(stream_ticks, "read", request)

    async def run():
        async with aclosing(adapter.batches(members, 0, START)) as feed:
            return await anext(feed), await anext(feed)
    (cursor, first), (end, second) = asyncio.run(run())
    assert (cursor, end) == (START+30_000, START+60_000)
    pin = digest(["MT5", FEED])
    assert request.await_args_list[0].args == (members, START, cursor, None, None)
    assert request.await_args_list[1].args == (members, cursor-2_000, end, FEED, pin)
    assert [r["identity"] for r in first] == [members[i]["identity"] for i in (0, 0, 1)]
    assert [r["ordinal"] for r in first] == [0, 1, 0]
    assert first[0]["bid"] == first[1]["bid"] == 111234
    assert first[0]["ask"] == 111245 and first[0]["volume"] == 7 and first[0]["flags"] == 6
    assert all(r["source_id"] == pin for r in first + second)
    # Emit the complete overlap. Storage recognizes duplicates, changed occurrences and late additions.
    assert second[0]["observed_ms"] == START+29_998
    assert second[1]["ordinal"] == 0 and second[2]["ordinal"] == 1 and second[2]["bid"] == 111233
    assert second[-1]["reason"] == "NO_TICKS" and second[-1]["start_ms"] == cursor
    assert second[-1]["end_ms"] == end and second[-1]["bid"] is None


def test_terminal_subdivision_retries_whole_window_and_fences_recovery(monkeypatch):
    read = AsyncMock(side_effect=[tick_history.RequestLimit(60_000), (FEED, []), (FEED, [])])
    monkeypatch.setattr(stream_ticks, "read", read)
    cursor, gaps = one([item()], START+5_000)
    assert cursor == START+20_000
    assert [call.args[1:3] for call in read.await_args_list] == [
        (START+3_000, START+35_000), (START+3_000, START+20_000)]
    assert gaps[0]["reason"] == "NO_TICKS"
    with pytest.raises(adapter.SourceError, match="BINDING_CHANGED"):
        one([item()], cursor, "0"*64)


@pytest.mark.parametrize("outcome,code,retry", [
    (recording_source.FeedChanged(), "BINDING_CHANGED", False),
    (tick_history.TickIntegrityError("UNVERIFIED_CLOCK"), "UNVERIFIED_CLOCK", False),
    (tick_history.TickIntegrityError("private"), "INVALID_TICK", False),
    (RuntimeError("private"), "SOURCE_UNAVAILABLE", True),
    (TimeoutError(), "SOURCE_TIMEOUT", True),
    ((FEED, [tick(symbol="EURUSD")]), "UNVERIFIED_MAPPING", False),
    ((FEED, [tick(bid=1.123456)]), "INVALID_TICK", False),
    ((FEED, [tick(ms=30_000)]), "CLOCK_DISCONTINUITY", False),
    (("private", []), "UNVERIFIED_CLOCK", False),
])
def test_terminal_rejection_never_exposes_provider_details(monkeypatch, outcome, code, retry):
    monkeypatch.setattr(stream_ticks, "read", AsyncMock(side_effect=[outcome]))
    with pytest.raises(adapter.SourceError) as error:
        one([item()])
    assert str(error.value) == error.value.code == code and error.value.retryable is retry


def test_scope_guards_before_connecting(monkeypatch):
    for entries in ([], [item()]*5, [item(), item()], [item(), item("KITE", "BSE", "TEST", ISIN)],
                    [item("OANDA_PRACTICE")], [item(provider_symbol="OTHER")],
                    [item(identity="a"*64)], [item("KITE", "NSE", "TEST", ISIN, reasons=["UNKNOWN_LISTING"])]):
        with pytest.raises(adapter.SourceError) as error:
            one(entries)
        assert not error.value.retryable
    with pytest.raises(adapter.SourceError, match="MT5_DISABLED"):
        one([item()])
    monkeypatch.setattr(adapter.supervisor_lock, "managed", lambda: True)
    with pytest.raises(adapter.SourceError, match="INTERACTIVE_REQUIRED"):
        one([item("KITE", "NSE", "TEST", ISIN)])


def test_terminal_identity_and_lot_verification(monkeypatch):
    monkeypatch.setattr(recording_source, "_feed", lambda _: ("synthetic", FEED))
    info = SimpleNamespace(name="EURUSD.a", currency_base="EUR", currency_profit="USD",
                           trade_tick_size=.00001, trade_contract_size=100000., volume_step=.01)
    terminal = SimpleNamespace(symbol_info=lambda _: info)
    stream_ticks.verify(terminal, [item()], digest(["MT5", FEED]))
    with pytest.raises(recording_source.FeedChanged):
        stream_ticks.verify(terminal, [item()], "0"*64)
    for key, value in (("name", "EURUSD"), ("currency_base", "GBP"), ("volume_step", .1)):
        with monkeypatch.context() as patch:
            patch.setattr(info, key, value)
            with pytest.raises(tick_history.TickIntegrityError, match="UNVERIFIED_MAPPING"):
                stream_ticks.verify(terminal, [item()], None)


def test_cancel_pending_terminal_read_terminates_only_its_helper(monkeypatch):
    worker = Mock()
    worker.poll.return_value = None
    launched = asyncio.Event()

    def launch(folder):
        request = json.loads((folder / "request").read_bytes())
        assert request["items"][0]["provider_symbol"] == "EURUSD.a"
        assert not {"database", "token", "account"} & request.keys()
        launched.set()
        return worker

    monkeypatch.setattr(stream_ticks, "enabled", lambda: None)
    monkeypatch.setattr(stream_ticks, "_launch", launch)
    monkeypatch.setattr(MT5_LOCK, "_helper", None)

    async def run():
        task = asyncio.create_task(stream_ticks.read([item()], START, START+1, None, None))
        await asyncio.wait_for(launched.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    worker.kill.assert_called_once()
    worker.stdin.close.assert_called_once()
    worker.wait.assert_called_once()
    assert not MT5_LOCK.locked()


def packet(**changes):
    return dict(symbol="TEST", mode="KITE_FULL", observed=START+59_000, received=START+59_999,
                bid=10005, ask=10010, last=10005, buy_qty=7, sell_qty=13, volume=30, quality="OBSERVED") | changes


def kite_fixture(monkeypatch, feed):
    @asynccontextmanager
    async def client(venue):
        assert venue == "NSE"
        yield object()
    tokens = {"KITE_API_KEY":"synthetic", "KITE_ACCESS_TOKEN":"private"}
    monkeypatch.setattr(providers, "env", tokens.get)
    monkeypatch.setattr(providers, "client", client)
    monkeypatch.setattr(providers, "instruments", AsyncMock(return_value={"TEST": (123, 5)}))
    monkeypatch.setattr(stream, "kite", feed)
    return tokens


def test_kite_repeated_clock_resume_and_no_rest_fallback(monkeypatch):
    closed = []
    async def feed(*args):
        try:
            yield [packet(), packet()]
            yield [packet(mode="KITE_RECONNECT", quality="INTERRUPTED")]
            pytest.fail("A fallback must not be consumed")
        finally:
            closed.append(True)
    kite_fixture(monkeypatch, feed)
    monkeypatch.setattr(providers, "now", Mock(side_effect=[START+60_000, START+60_020]))

    async def run():
        items = [item("KITE", "NSE", "TEST", ISIN)]
        async with aclosing(adapter.batches(items, START+50_000, START)) as subscription:
            cursor, rows = await anext(subscription)
            assert rows[0]["reason"] == "RECONNECT" and rows[0]["end_ms"] == START+59_999
            assert [row["bid"] for row in rows[1:]] == [10005,10005]
            assert rows[1]["ordinal"] + 1 == rows[2]["ordinal"]
            assert rows[1]["buy_qty"] == 7 and rows[1]["sell_qty"] == 13
            assert "private" not in json.dumps(rows)
            end, gaps = await anext(subscription)
            assert end > cursor and gaps[0]["reason"] == "RECONNECT"
            assert gaps[0]["source_id"] == rows[1]["source_id"]
            with pytest.raises(adapter.SourceError, match="SOURCE_UNAVAILABLE"):
                await anext(subscription)
    asyncio.run(run())
    assert closed == [True]


def test_kite_binding_change_drops_pending_packet_and_closes(monkeypatch):
    stopped = []
    async def feed(*args):
        try:
            tokens["KITE_ACCESS_TOKEN"] = "rotated"
            yield [packet()]
        finally:
            stopped.append(True)
    tokens = kite_fixture(monkeypatch, feed)
    entries = [item("KITE", "NSE", "TEST", ISIN)]
    with pytest.raises(adapter.SourceError, match="BINDING_CHANGED"):
        one(entries)
    assert stopped == [True]
    providers.instruments.return_value = {"TEST": (999, 5)}
    with pytest.raises(adapter.SourceError, match="UNVERIFIED_MAPPING"):
        one(entries)


@pytest.mark.parametrize("changes, reason", [
    ({"observed": START-1}, "BEFORE_START"), ({"bid": 10015}, "NO_BOOK"),
    ({"bid": 10004}, "OFF_TICK"), ({"quality": "STALE"}, "STALE"),
    ({"observed": START+60_000}, "FUTURE"), ({"observed": START+1}, "STALE"),
])
def test_bad_cash_quotes_are_explicit_gaps(monkeypatch, changes, reason):
    async def feed(*args):
        yield [packet(**changes)]
    kite_fixture(monkeypatch, feed)
    _, rows = one([item("KITE", "NSE", "TEST", ISIN)])
    assert rows[0]["reason"] == "INITIAL_WAIT"
    assert rows[-1]["reason"] == reason and rows[-1]["bid"] is rows[-1]["ask"] is None


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_upstox_verifies_actual_token_and_symbol_without_network(monkeypatch, venue):
    entry = item("UPSTOX", venue, "TEST", ISIN)
    monkeypatch.setattr(providers, "env", lambda name: "private")
    book = dict(instrument_token=entry["provider_symbol"], symbol="TEST",
                timestamp="2026-02-02T02:40:59+00:00", last_price=100.05, volume=15,
                depth={"buy":[dict(price=100.05,quantity=3)], "sell":[dict(price=100.10,quantity=7)]})
    fetch = AsyncMock(return_value={"book": book})
    monkeypatch.setattr(sources, "fetch", fetch)
    _, rows = one([entry])
    fetch.assert_awaited_once_with("/v2/market-quote/quotes", {"instrument_key": venue+"_EQ|"+ISIN})
    assert rows[0]["reason"] == "INITIAL_WAIT"
    assert rows[-1]["kind"] == "QUOTE" and rows[-1]["bid"] == 10005 and rows[-1]["sell_qty"] == 7
    assert "private" not in json.dumps(rows)
    book["symbol"] = "DIFFERENT"
    with pytest.raises(adapter.SourceError, match="UNVERIFIED_MAPPING"):
        one([entry])
    fetch.side_effect = HTTPException(429, "private")
    with pytest.raises(adapter.SourceError, match="RATE_LIMITED") as error:
        one([entry])
    assert error.value.retryable


def test_initial_cash_silence_and_same_millisecond_reconnect(monkeypatch):
    async def feed(*args):
        yield [packet(received=START+60_000)]
    kite_fixture(monkeypatch, feed)
    providers.instruments.return_value = {"TEST": (123, 5), "PEER": (456, 5)}
    members = [item("KITE","NSE","TEST",ISIN), item("KITE","NSE","PEER","INE000A01002",provider_symbol="456")]
    cursor, rows = one(members)
    first = rows[1]
    assert rows[0]["start_ms"] == START and rows[0]["end_ms"] == cursor
    assert rows[2]["reason"] == "SYMBOL_SILENCE" and rows[2]["identity"] == members[1]["identity"]
    assert rows[2]["start_ms"] == START and rows[2]["end_ms"] == cursor
    monkeypatch.setattr(providers, "now", lambda: cursor+1)
    _, resumed = one(members, cursor, first["source_id"])
    assert resumed[0]["reason"] == "RECONNECT"
    assert resumed[1]["received_ms"] == first["received_ms"]
    assert resumed[1]["ordinal"] > first["ordinal"]


@pytest.mark.parametrize("provider", ["KITE", "UPSTOX", "MT5"])
def test_fence_is_checked_before_each_provider_read(monkeypatch, provider):
    async def forbidden(*args):
        pytest.fail("Read attempted while fenced")
    kite_fixture(monkeypatch, forbidden)
    tokens = {"UPSTOX_ACCESS_TOKEN":"private","KITE_API_KEY":"synthetic","KITE_ACCESS_TOKEN":"private"}
    monkeypatch.setattr(providers, "env", tokens.get)
    monkeypatch.setattr(stream_ticks, "read", forbidden)
    monkeypatch.setattr(sources, "market_quotes", forbidden)
    member = item() if provider == "MT5" else item(provider, "NSE", "TEST", ISIN)
    failure = HTTPException(409, "private")
    check = AsyncMock(side_effect=[None, failure] if provider == "KITE" else [failure])

    async def run():
        async with aclosing(adapter.batches([member], 0, START, before_read=check)) as subscription:
            await anext(subscription)

    with pytest.raises(adapter.SourceError, match="SOURCE_UNAVAILABLE") as error:
        asyncio.run(run())
    assert check.await_count == (2 if provider == "KITE" else 1)
    assert error.value.retryable and "private" not in str(error.value)


def test_cancelled_idle_kite_generator_closes_subscription(monkeypatch):
    opened, closed = asyncio.Event(), asyncio.Event()

    async def feed(*args):
        try:
            opened.set()
            await asyncio.Event().wait()
            yield []
        finally:
            closed.set()

    kite_fixture(monkeypatch, feed)

    async def run():
        async with aclosing(adapter.batches([item("KITE", "NSE", "TEST", ISIN)], 0, START)) as subscription:
            task = asyncio.create_task(anext(subscription))
            await asyncio.wait_for(opened.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert closed.is_set()

    asyncio.run(run())


def test_fence_changes_while_waiting_for_terminal(monkeypatch):
    monkeypatch.setattr(stream_ticks, "enabled", lambda: None)
    terminal = Mock()
    terminal.acquire.side_effect = [False, True]
    monkeypatch.setattr(stream_ticks, "MT5_LOCK", terminal)
    check = AsyncMock(side_effect=[None, HTTPException(409, "private")])

    async def run():
        async with aclosing(adapter.batches([item()], 0, START, before_read=check)) as subscription:
            await anext(subscription)

    with pytest.raises(adapter.SourceError, match="SOURCE_UNAVAILABLE"):
        asyncio.run(run())
    terminal.release.assert_called_once()
    assert check.await_count == 2


@pytest.mark.parametrize("raw,expected", [
    (1.11234, 1.11234),
    (1.0713300000000001, 1.07133),
    (1.0713299999999997, 1.07133),
    (1.0713300000000006, None),
    (1.071331, None),
])
def test_worker_round_trip_carries_only_verified_tick_fields(tmp_path, monkeypatch, raw, expected):
    monkeypatch.setattr(stream_ticks, "enabled", lambda: None)
    monkeypatch.setattr(stream_ticks, "Thread", Mock())
    fake = object()
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake)
    verify = Mock()
    monkeypatch.setattr(stream_ticks, "verify", verify)

    def synthetic(aliases, start, end, feed, *, check):
        check()
        assert aliases == ["EURUSD.a"] and start == START and end == START + 30_000
        return FEED, tick_history.TickBatch([tick(bid=raw)], 1)

    monkeypatch.setattr(tick_history, "read_ticks", synthetic)
    request = dict(items=[item()], start=START, end=START+30_000, owner="test", request="synthetic",
                   mode="ticks", expected=None, feed=None, deadline=stream_ticks.monotonic()+2)
    (tmp_path/"request").write_text(json.dumps(request))
    stream_ticks._serve(tmp_path)
    verify.assert_called_once_with(fake, request["items"], None)
    response = (tmp_path/"response").read_bytes()
    feed, ticks = stream_ticks.recording_worker._decode(response, request)
    assert feed == FEED
    if expected is None:
        with pytest.raises(adapter.SourceError, match="INVALID_TICK"):
            adapter._ticks([item()], ticks, "test", START, START, START+30_000, START+50_000)
    else:
        assert ticks == [tick(bid=expected)]
    with pytest.raises(RuntimeError, match="Unexpected recorder response"):
        stream_ticks.recording_worker._decode(response, dict(request, request="different"))
