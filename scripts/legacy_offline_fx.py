"""Synthetic FX inputs, including request-only launch receipts with every worker disabled."""

import lzma
import os
import sqlite3
import struct
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import httpx


@contextmanager
def _memory_profile():
    """Discard even a temporarily enabled archive watch or unclaimed recovery on exit."""
    from research_backend.app import db

    class MemorySQLite:
        def __getattr__(self, name):
            return getattr(sqlite3, name)

        def connect(self, path, **options):
            if path != str(db.DATABASE):
                raise ValueError("Unexpected profile connection")
            return sqlite3.connect("file:offline_fx?mode=memory&cache=shared", uri=True, **options)

    # Redirect only the file name. Keep the actual connection class,
    # immutable evidence triggers, integrity checks and clock functions.
    with closing(db.connect()) as source, patch.object(db, "sqlite3", MemorySQLite()), closing(db.connect()) as anchor:
        source.backup(anchor)
        for key in ("foreign_keys", "recursive_triggers"):
            if anchor.execute("PRAGMA " + key).fetchone()[0] != 1:
                raise AssertionError("Missing SQLite protection")
        if not isinstance(anchor, db._TrackingConnection):
            raise AssertionError("Lost transaction tracking")
        yield


async def _rolling(check, now):
    from research_backend.app.markets import providers, stream_store

    stream, owner = "b" * 64, "c" * 32
    quote = dict(
        identity="d" * 64,
        source_id="e" * 64,
        observed_ms=now - 5,
        received_ms=now - 4,
        ordinal=0,
        bid=110000,
        ask=110005,
        kind="QUOTE",
    )
    revision = dict(quote, bid=110001, received_ms=now - 3)
    gap = dict(
        identity=quote["identity"], observed_ms=now - 2, received_ms=now, ordinal=0, kind="GAP", reason="NO_QUOTES"
    )
    with patch.object(providers, "now", return_value=now):
        generation = stream_store.claim(stream, owner)["generation"]
        stream_store.append(stream, owner, generation, expected_cursor=0, cursor=3, rows=[quote, revision, gap])
        state = stream_store.release(stream, owner, generation)
        if state["active"] or state["revisions"] != 1 or state["gaps"] != 1:
            raise AssertionError("Expected a released quote stream")
        path = "markets/rolling/{stream_id}"
        values = dict(stream_id=stream)
        result = await check(path, values)
        rows = result["events"]
        if (
            result["order_authority"]
            or any("source_id" in item for item in rows)
            or [r["kind"] for r in rows] != ["QUOTE", "REVISION", "GAP"]
        ):
            raise AssertionError("Unexpected public stream replay")
        tail = await check(path, values, "?after=1&limit=1", label="resume")
        if tail["events"] != rows[1:2]:
            raise AssertionError("Unexpected stream cursor")
        await check(path, values, "?after=4", label="beyond", status=409)


async def _heartbeat(check, now):
    from research_backend.app import broker_heartbeat as hb
    from research_backend.app import main

    monitor = hb.Monitor()
    symbol = "AUDUSD"
    sample = dict(
        symbol=symbol, observed_ms=now, connection="CONNECTED", feed_id="synthetic", quote_ms=now - 1000, reason=None
    )
    monitor.latest[symbol] = sample
    monitor.leases[symbol] = float("inf")
    with (
        patch.object(main.app.state, "broker_monitor", monitor, create=True),
        patch.object(monitor, "ensure_running", return_value=None) as launch,
        patch.object(hb, "probe", side_effect=AssertionError("No terminal probes")),
        patch.object(hb, "now_ms", return_value=now) as clock,
    ):
        hb.record({symbol: sample})
        path = "market/mt5/heartbeat"
        query = "?symbol=" + symbol
        fresh = await check(path, query=query, label="launch-stub")
        clock.return_value = now + hb.MAX_SAMPLE_AGE_MS + 1
        expired = await check(path, query=query, label="launch-stub-expired")
        history = await check(path + "/history", query=query, label="synthetic")
        if (
            fresh["freshness"] != "FRESH"
            or expired["reason"] != "HEARTBEAT_EXPIRED"
            or history != [fresh]
            or monitor.task is not None
            or launch.call_count != 2
        ):
            raise AssertionError("Unexpected observation expiry or sampler")
        monitor.leases.clear()


async def _imports(check, stamp, start):
    from research_backend.app import dukascopy_source, historical_import, main, storage

    client = httpx.Client
    minute = struct.pack(">IIIff", 123, 108140, 108120, 2, 1)
    data = lzma.compress(minute, format=lzma.FORMAT_ALONE)
    url = "https://datafeed.dukascopy.com/datafeed/EURUSD/2025/00/02/03h_ticks.bi5"
    calls = []

    def serve(request):
        if request.method != "GET" or str(request.url) != url or "authorization" in request.headers:
            raise AssertionError("Unexpected hourly request")
        calls.append(str(request.url))
        return httpx.Response(200, stream=httpx.ByteStream(data))

    def rates(symbol, timeframe, limit, *, provenance):
        if (symbol, timeframe, limit) != ("EURUSD", "M1", 10):
            raise AssertionError("Unexpected import")
        provenance.update(feed_id="mt5:synthetic", price_basis="BID")
        return _bars(symbol, start)[:limit]

    deal = dict(
        broker_key="synthetic", deal_id="test-fill", symbol="EURUSD", payload=dict(price=1.08, volume=1, time=start)
    )
    with (
        patch.object(storage, "utc_now", return_value=stamp),
        patch.object(historical_import, "utc_now", return_value=stamp),
        patch.object(main, "utc_now", return_value=stamp),
        patch.object(main, "mt5_rates", side_effect=rates),
        patch.object(main, "mt5_recent_deals", return_value=[deal]) as deals,
        patch.object(main, "uuid", SimpleNamespace(uuid4=lambda: UUID(int=9700))),
        patch.object(dukascopy_source.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(serve), **kw)),
    ):
        receipt = await check("market/import/dukascopy-hour", body=dict(symbol="EURUSD", day="2025-01-02", hour=3))
        if calls != [url] or receipt["source"]["sha256"] != sha256(data).hexdigest() or receipt["live"]:
            raise AssertionError("Unexpected archive import")
        await check("market/import/mt5", body=dict(symbol="EURUSD", timeframe="M1", limit=10))
        for name, count in (("synthetic", 1), ("duplicate", 0)):
            summary = await check("market/import/mt5-deals", query="?days=1", body={}, label=name)
            if summary["imported"] != count or summary["seen"] != 1:
                raise AssertionError("Unexpected deal deduplication")
        if deals.call_count != 2:
            raise AssertionError("Unexpected deal read count")
        await check("market/imported-deals", label="synthetic")


def _bars(symbol, start):
    values = {"EURUSD": [10, 11, 14, 11, 10, 11, 16, 11, 10, 11], "GBPUSD": [22, 24, 29, 24, 22, 24, 27, 24, 22, 24]}
    return [
        dict(time=start + 60 * i, open=x, high=x + 1, low=x - 1, close=x) for i, x in enumerate([*values[symbol], 99])
    ]


async def _smt(check, now):
    from research_backend.app import db, main
    from research_backend.app import indicator_routes as routes

    end = now // 60_000 * 60
    feed = "mt5:synthetic"

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return datetime.fromtimestamp(end, tz)

    def rates(symbol, timeframe, limit, *, include_latest, provenance, last_open):
        if timeframe != "M1" or limit != 600 or not include_latest or last_open not in (end - 120, end - 60):
            raise AssertionError("Unexpected paired historical read")
        provenance.update(feed_id=feed, price_basis="BID")
        return _bars(symbol, end - 600)

    with (
        patch.object(routes, "datetime", Frozen),
        patch.object(routes, "mt5_live_feed_id", return_value=feed),
        patch.object(routes, "mt5_rates", side_effect=rates),
    ):
        payload = dict(
            primary_symbol="EURUSD",
            comparison_symbol="GBPUSD",
            timeframe="M1",
            period=2,
            alignment_bars=0,
            alert_after=end - 60,
        )
        path = "indicators/smt/live"
        before = await check(path, body=dict(payload, available_through=end - 60), label="candidate")
        after = await check(path, body=dict(payload, available_through=end), label="synthetic")
        if (
            before["alerts"]
            or before["events"][0]["status"] != "SMT_CANDIDATE"
            or after["alerts"][0]["confirmed_at"] != end
            or after["coverage"]["paired_candle_count"] != 10
        ):
            raise AssertionError("Forming bar crossed the confirmed prefix")

    # Legacy London has already published these paired synthetic M5 partitions.
    rows = db.rows(
        "SELECT id,sha256,symbol,first_time,rows_count FROM datasets WHERE feed_id=? AND timeframe='M5'",
        ("synthetic-london",),
    )
    pins = {item["symbol"]: dict(id=item["id"], sha256=item["sha256"]) for item in rows}
    start = int(datetime(2025, 11, 12, 9, 55, tzinfo=UTC).timestamp())
    watch = dict(primary=pins["EURUSD"], comparison=pins["GBPUSD"], start=start, end=start + 14 * 300)
    path = "indicators/smt/monitor"
    if db.one("SELECT 1 FROM smt_monitor"):
        raise AssertionError("Expected a disabled monitor")
    with (
        patch.object(main.app.state, "smt_monitor", {}, create=True),
        patch.object(routes, "time_ns", return_value=now * 1_000_000),
        patch.object(routes, "poll_monitor", side_effect=AssertionError("No monitor polling")),
    ):
        config = await check(path + "/archive", body=watch, label="memory-only")
        try:
            saved = await check(path, label="memory-only")
            if not config["enabled"] or saved["configuration"]["archive"] != config["archive"]:
                raise AssertionError("Wrong archive pins")
        finally:
            await check(
                path,
                body=dict(primary_symbol="EURUSD", comparison_symbol="GBPUSD", timeframe="M5", enabled=False),
                label="memory-only",
            )
        if db.one("SELECT 1 FROM smt_monitor"):
            raise AssertionError("Monitor setting survived cancellation")


async def _recovery(check, now):
    from research_backend.app import db, main, tick_capture, tick_history
    from research_backend.app import quote_recording as rec

    recorder = rec.QuoteRecorder()
    # The real handlers claim records; the launch boundary is inert. Advance
    # only two synthetic, bounded windows directly through the storage primitive.
    launches = []

    async def dormant(key, config, *, recovery=False):
        if config.mode != "TICKS" or config.symbols != ["EURUSD"]:
            raise AssertionError("Unexpected recording request")
        launches.append((key, recovery))
        return key

    def publish(key):
        window = tick_capture.next_window(key, now)
        ms = window.cursor + 500
        tick = tick_history.Tick("EURUSD", ms, ms, ms + 1, 0, 1.1, 1.1002, 0.0, 0, 0.0, 6)
        return tick_capture.commit(window, "synthetic-fx", [tick])

    with (
        patch.object(main.app.state, "quote_recorder", recorder, create=True),
        patch.object(recorder, "launch", dormant),
        patch.object(rec, "uuid4", side_effect=[UUID(int=i) for i in range(9710, 9714)]),
        patch.object(rec, "now_ms", lambda: now),
        patch.object(tick_capture, "time_ns", lambda: now * 1_000_000),
    ):
        root = "market/recordings"
        first = await check(
            root, body=dict(mode="TICKS", symbols=["EURUSD"], minutes=1), status=201, label="launch-stub"
        )
        key = first["id"]
        now += 5000
        if not publish(key):
            raise AssertionError("Expected a partial recording")
        now += 5000
        rec.finish(key, "INTERRUPTED", "SHUTDOWN")
        path = root + "/{key}/recover"
        child = await check(path, dict(key=key), body={}, status=201, label="launch-stub")
        child_id = child["id"]
        if (
            launches != [(key, False), (child_id, True)]
            or recorder.tasks
            or child["ticks"]["parent_id"] != key
            or child["ticks"]["from_ms"] != now - 5000
            or child["ticks"]["until_ms"] != now
            or publish(child_id)
        ):
            raise AssertionError("Unexpected recording recovery boundary")
        detail = await check(root + "/{key}", dict(key=child_id), label="synthetic-recovered")
        if detail["state"] != "COMPLETE" or detail["samples"] != 1:
            raise AssertionError("Incomplete synthetic recovery")
        await check(path, dict(key=key), body={}, status=409, label="already-claimed")
        if db.one("SELECT 1 FROM quote_recordings WHERE state='RUNNING'"):
            raise AssertionError("Unexpected outstanding claim")


async def exercise(check, stamp):
    from research_backend.app import db, storage

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if not all(path.resolve().is_relative_to(root) for path in (db.DATABASE, storage.MARKET_DIR)):
        raise RuntimeError("Expected the isolated storage profile")
    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    await _imports(check, stamp, now // 1000 - 600)
    with _memory_profile():
        await _rolling(check, now)
        await _heartbeat(check, now)
        await _stream(check, now)
        await _smt(check, now)
        await _recovery(check, now)


async def _stream(check, now):
    from research_backend.app import main, mt5_stream

    hub = mt5_stream.Mt5StreamHub(cadence_seconds=1)
    sample = dict(
        symbol="EURUSD",
        timeframe="M5",
        feed_id="synthetic",
        price_basis="BID",
        candles=[
            dict(time=now // 1000 - delta, open=1.11, high=1.12, low=1.10, close=1.11, volume=100)
            for delta in (600, 300)
        ],
    )

    def close_after_snapshot():
        (sub,) = hub._subscribers
        sub.queue.put_nowait(None)

    with (
        patch.object(main, "mt5_stream_hub", hub),
        patch.object(hub, "_read_candles", return_value=sample) as read,
        patch.object(hub, "_ensure_worker", side_effect=close_after_snapshot),
    ):
        result = await check(
            "market/mt5/stream", query="?symbol=EURUSD&timeframe=M5&limit=2&include_latest=false", label="launch-stub"
        )
        read.assert_awaited_once_with("EURUSD", "M5", 2, False)
        if result.count(b"event: snapshot") != 1 or hub.worker_running or hub.subscriber_count:
            raise AssertionError("Synthetic stream remained open")
