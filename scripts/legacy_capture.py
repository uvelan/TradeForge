"""Closed synthetic recordings, arrival manifests and disabled controls in the legacy harness."""

import lzma
import os
import struct
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID


async def _arrivals(check, now):
    from research_backend.app import arrival_capture, main, smt_causal
    from research_backend.tests import arrival_fixtures

    root = "market/arrival"
    start = int(datetime(2025, 7, 14, 10, tzinfo=UTC).timestamp())
    end = start + 15 * 60
    feed = "capture-" + "7" * 40
    pair = {}
    # Create the dormant state normally supplied by the app lifespan. No task is started.
    clock = arrival_capture.CaptureClock(wall=lambda: now * 1_000_000, monotonic=lambda: 0)
    with (
        patch.object(main.app.state, "arrival_capture", arrival_capture.CaptureManager(), create=True),
        patch.object(arrival_capture, "CaptureClock", return_value=clock),
        patch.object(arrival_capture, "uuid4", return_value=UUID(int=7203)),
        patch.object(arrival_fixtures, "uuid4", side_effect=[UUID(int=7201), UUID(int=7202)]),
    ):
        await check(root + "/capture")
        await check(root + "/capture/stop", body={})
        for side, symbol, high in (("primary", "EURUSD", 18), ("comparison", "GBPUSD", 13)):
            bars = [
                dict(time=start + 60 * i, open=p, high=p + 1, low=p - 1, close=p)
                for i, p in enumerate([10, 11, 15, 11, 10, 11, high, 11, 10, 11, 11, 11, 11, 11, 11])
            ]
            window = dict(symbol=symbol, timeframe="M1", start=start, end=end, cutoff=end)
            # The repository's synthetic writer builds local observation, receipt and publication rows.
            expected = arrival_fixtures.trusted_archive(bars, provider="MT5", feed=feed, **window)
            manifest = await check(
                root + "/manifests", label=side, body=dict(**window, feed_id=feed, price_basis="BID")
            )
            if manifest != expected:
                raise AssertionError("Different seals for identical synthetic observations")
            fields = ("feed_id", "symbol", "timeframe", "price_basis", "start", "end", "calendar", "partitions")
            pair[side] = dict(source="MT5_SAVED", arrival_manifest=manifest["id"], **{k: manifest[k] for k in fields})

        path = root + "/manifests/{manifest_id}"
        key = {"manifest_id": pair["primary"]["arrival_manifest"]}
        await check(path, key)
        await check(path + "/aggregate-m5", key, body={})
        query = dict(**pair, cutoff=end)
        await check(root + "/readiness", body=query)
        with patch.object(smt_causal, "perf_counter", return_value=1.0):
            await check(root + "/exact-pair", body=query)


async def _recordings(check, now):
    from research_backend.app import db, main, quote_recording, recording_watch

    # Use the already sealed synthetic gap and retest tape from legacy_replay.
    tape = db.one(
        "SELECT id FROM quote_recordings WHERE state='COMPLETE' AND feed_id=? AND samples=48", ("synthetic-fixture",)
    )
    if not tape:
        raise AssertionError("Missing completed legacy replay tape")
    values = {"key": tape["id"]}
    with (
        patch.object(main.app.state, "quote_recorder", quote_recording.QuoteRecorder(), create=True),
        patch.object(recording_watch, "time_ns", return_value=now * 1_000_000),
    ):
        await check("market/recordings/{key}/stop", values, body={})
        root = "market/engine/watch"
        rule = dict(name="Synthetic range", kind="BREAKOUT", lookback=3, symbol="EURUSD")
        settings = await check(root + "/settings", body=dict(revision=0, enabled=False, rules=[rule]))
        scan = await check(root + "/scan/{key}", values, body={"revision": settings["revision"]})
        # Resume the synchronous historical scan from an interrupted first checkpoint.
        recording_watch.mark_failed(scan["id"], scan["processed_ms"])
        await check(root + "/runs/{run_id}/retry", {"run_id": scan["id"]}, body={})
        recording_watch.advance(scan["id"])
        inbox = await check(root + "/inbox", query=f"?run_id={scan['id']}", label="closed")
        if inbox["runs"][0]["state"] != "COMPLETE" or not inbox["items"]:
            raise AssertionError("Synthetic scan did not produce an alert")
        path = root + "/alerts/{alert_id}"
        key = {"alert_id": inbox["items"][0]["id"]}
        await check(
            path + "/review", key, body=dict(revision=0, status="REVIEWED", note="Synthetic close outside range")
        )
        await check(path, key)

    raw = await check("market/recordings/{key}/download", values)
    archive = "market/engine/sessions/{key}/archive"
    saved = await check(archive, values, body={})
    restored = await check(archive, values)
    if restored != raw or sha256(raw).hexdigest() != saved["sha256"]:
        raise AssertionError("Archived ticks differ from the closed recording")


async def _uploads(check):
    payload = lzma.compress(b"".join(struct.pack(">IIIff", i * 60_000, 110010 + i, 110000 + i, 1, 1) for i in range(5)))
    files = {"file": ("synthetic.bi5", payload, "application/octet-stream")}
    await check("market/import/bi5", query="?symbol=EURUSD&day=2025-07-14&hour=10", files=files)
    await check("market/import/reviewed", files=files, status=422, label="unreviewed")
    hour = int(datetime(2025, 7, 14, 10, tzinfo=UTC).timestamp())
    peer = lzma.compress(b"".join(struct.pack(">IIIff", i * 60_000, 130010 + i, 130000 + i, 1, 1) for i in range(5)))
    await check(
        "forex/bi5",
        query=f"?symbol=GBPUSD&hour={hour}",
        files={"file": ("10h_ticks.bi5", peer, "application/octet-stream")},
    )


async def _disabled(check):
    from research_backend.app import main, operations

    with patch.object(main.app.state, "smt_monitor", {}, create=True):
        await check(
            "indicators/smt/monitor",
            body=dict(primary_symbol="EURUSD", comparison_symbol="GBPUSD", timeframe="M5", enabled=False),
        )
        await check("indicators/smt/monitor")

    await check("operations/settings", body=dict(revision=0, recovery=False, backup_utc=None, template=None))
    await check("operations/settings", label="disabled")
    await check("operations/integrity", body={})
    with patch.object(operations, "disk_usage", return_value=SimpleNamespace(free=2**35)):
        await check("operations/health")


async def exercise(check, stamp):
    from research_backend.app import db, historical_import, quote_recording, storage, tick_capture

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if any(not path.resolve().is_relative_to(root) for path in (db.DATABASE, storage.MARKET_DIR)):
        raise RuntimeError("Synthetic recording paths escaped isolated storage")
    now = int(datetime.fromisoformat(stamp).timestamp() * 1000)
    with (
        patch.object(storage, "utc_now", return_value=stamp),
        patch.object(historical_import, "utc_now", return_value=stamp),
        patch.object(quote_recording, "now_ms", return_value=now),
        patch.object(tick_capture, "time_ns", return_value=now * 1_000_000),
    ):
        await _arrivals(check, now)
        await _recordings(check, now)
        await _uploads(check)
        await _disabled(check)
