"""Exact London replay and recorded checkpoints on disposable synthetic partitions."""

import lzma
import os
import struct
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch


async def _london(check):
    from research_backend.app import db, storage

    seed = datetime(2025, 11, 12, 9, 55, tzinfo=UTC)
    start = int(seed.timestamp())
    date = seed.date().isoformat()
    feed = "synthetic-london"
    source = "DUKASCOPY_SAVED"
    feeds, prices, pins = {}, {}, {}
    for side, symbol, values in (
        ("primary", "EURUSD", [10, 11, 14, 11, 10, 11, 16, 11, 10, 11, 11, 11, 16, 12]),
        ("comparison", "GBPUSD", [22, 24, 29, 24, 22, 24, 27, 24, 22, 24, 22, 24, 24, 24]),
    ):
        bars = [dict(time=start + i * 300, open=p, high=p + 1, low=p - 1, close=p) for i, p in enumerate(values)]
        if side == "primary":
            bars[12]["high"] = 18
        part = storage.write_partition("DUKASCOPY", feed, symbol, "candles", "M5", "BID", bars)
        prices[side] = bars
        feeds[side + "_feed"] = dict(
            source=source, symbol=symbol, feed_id=feed, price_basis="BID", dataset_id=part["id"]
        )
        pins[side] = dict(id=part["id"], sha256=part["sha256"])

    # A valid configuration would enable monitoring. Only test rejection of a changed pin.
    assert not db.one("SELECT 1 FROM smt_monitor")
    watch = dict(**pins, start=start, end=start + 14 * 300)
    watch["primary"] = dict(pins["primary"], sha256="0" * 64)
    await check("indicators/smt/monitor/archive", body=watch, status=409, label="bad-pin")
    assert not db.one("SELECT 1 FROM smt_monitor")

    rules = dict(period=2, alignment_bars=0, tolerance_bps=0, relationship="POSITIVE")
    result = await check("indicators/smt", body=dict(**feeds, **prices, **rules, timeframe="M5"), label="london")
    event = next(e for e in result["events"] if e["status"] == "SMT_CONFIRMED")
    # Project each recorded transition separately, as an offline signal archive would.
    # The basic indicator response has transition times but no chart_cutoff.
    from research_backend.app import smt_history

    provenance = dict(timeframe="M5", authority="HISTORICAL_SIMULATION", watch_start=start, watch_end=watch["end"])
    for side, pin in pins.items():
        provenance[side] = dict(**feeds[side + "_feed"], sha256=pin["sha256"], partitions=[pin])
    scope = smt_history.scope_key(provenance, result["rules"])
    for index, transition in enumerate(event["transitions"]):
        revision = dict(
            event,
            status=transition["status"],
            transitions=event["transitions"][: index + 1],
            chart_cutoff=transition["time"],
        )
        smt_history.record_smt([revision], scope, provenance, result["rules"])
    ref = dict(event_key=smt_history.event_identity(scope, event), status=event["status"])
    root = "replay/sessions"
    signal = await check(
        root,
        body=dict(symbol="EURUSD", source=source, timeframe="M5", signal_reference=ref),
        status=201,
        label="london",
    )
    path = root + "/{session_id}"
    key = dict(session_id=signal["id"])
    await check(path + "/london-workspace", key, body={}, status=409, label="absent-minutes")
    for side, bars in prices.items():
        # Each group of five minutes must reproduce its recorded OHLC exactly.
        minutes = [dict(bar, time=bar["time"] + i * 60) for bar in bars for i in range(5)]
        symbol = feeds[side + "_feed"]["symbol"]
        storage.write_partition("DUKASCOPY", feed, symbol, "candles", "M1", "BID", minutes)
    linked = await check(path + "/london-workspace", key, body={})
    native = dict(session_id=linked["session_id"])
    session = await check(path, native, label="london")
    cutoff = linked["time"] + 60
    assert session["market"]["replay_cutoffs"][linked["position"]] == cutoff
    assert session["request"]["london_origin"] == dict(**key, signal_reference=ref, cutoff=cutoff)
    query = f"?cutoff={cutoff}"
    await check(path + "/london-setup", native, f"?cutoff={cutoff - 1}", status=422, label="uncaptured")
    for sweep in ("false", "true"):
        q = query + "&require_sweep=" + sweep
        detail = await check(path + "/london-setup", native, q, label=sweep)
        report = await check(path + "/london-range", native, q + f"&first={date}&last={date}", label=sweep)
        (day,) = report["days"]
        assert day["window"] == detail["window"] and day["date"] == date
        assert day["missing"] == {"EURUSD": [], "GBPUSD": []}
        assert detail["cutoff"] == report["cutoff"] == cutoff
        assert report["primary_pins"] and report["peer_pins"]
    await check(path + "/london-range", native, query + f"&first={date}&last=2025-11-13", status=422, label="future")


async def _recorded(check):
    from research_backend.app import db, historical_import
    from scripts import month_archive
    from scripts.legacy_strategies import BASE

    # The legacy_capture fixture has already registered the entire source hour.
    hour = int(datetime(2025, 7, 14, 10, tzinfo=UTC).timestamp())
    saved = db.one(
        """SELECT source_sha256 FROM historical_imports WHERE feed_id=? AND symbol='EURUSD'
        AND source_start=? AND source_end=?""",
        (historical_import.FEED, hour, hour + 3600),
    )
    assert saved
    with patch.object(month_archive, "acquire", side_effect=AssertionError("Unexpected archive fetch")):
        retry = await check("forex/retry", query=f"?hour={hour}", body={})
        assert retry["status"] == "Already registered" and retry["pins"][0]["source_sha256"] == saved["source_sha256"]

    (run,) = db.rows("""SELECT id FROM historical_strategy_runs
        WHERE json_extract(payload,'$.selection.id')='INTEGRITY_FIXTURE'""")
    path = "historical-strategy-runs/v1/{run_id}/recorded-replay"
    key = dict(run_id=run["id"])
    ticks = lzma.compress(b"".join(struct.pack(">IIIff", i * 60000, 110010 + i, 110000 + i, 1, 1) for i in range(60)))
    await check(
        "market/import/bi5",
        query="?symbol=EURUSD&day=2020-01-02&hour=11",
        files={"file": ("synthetic.bi5", ticks, "application/octet-stream")},
        label="london",
    )
    spec = dict(start=BASE, end=BASE + 7200, cutoff_ms=(BASE + 4200) * 1000)
    first = await check(path, key, body=spec)
    assert first["observed_quotes"] == 11 and first["unverified_intervals_ms"]
    spec.update(cutoff_ms=spec["end"] * 1000, resume=first["session_id"])
    final = await check(path, key, body=spec, label="resume")
    assert final["observed_quotes"] == 60 and final["session_id"] == first["session_id"]
    for label, checkpoint in (("early", first), ("latest", final)):
        query = f"?session_id={checkpoint['session_id']}&cutoff_ms={checkpoint['cutoff_ms']}"
        saved = await check(path, key, query, label=label)
        assert saved == {k: v for k, v in checkpoint.items() if k not in ("parquet_reads", "bi5_reads")}


async def exercise(check, stamp):
    from research_backend.app import db, domain, historical_import, main, storage

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if not all(p.resolve().is_relative_to(root) for p in (db.DATABASE, storage.MARKET_DIR)):
        raise RuntimeError("London fixtures escaped isolated storage")
    with (
        patch.object(storage, "utc_now", return_value=stamp),
        patch.object(historical_import, "utc_now", return_value=stamp),
        patch.object(main, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
    ):
        await _london(check)
        await _recorded(check)
