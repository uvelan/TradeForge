"""Offline legacy responses for synthetic frozen history, research and recording review."""

import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

START = int(datetime(2025, 11, 13, 13, tzinfo=UTC).timestamp())
FEED = "synthetic-fixture"
SOURCE = "DUKASCOPY_SAVED"
PAIR = ("EURUSD", "GBPUSD")


def _bars(prices, step):
    return [dict(time=START + i * step, open=p, high=p + 1, low=p - 1, close=p) for i, p in enumerate(prices)]


async def _replay(check):
    from research_backend.app import smt_causal, storage

    # Two unequal highs followed by a sweep and a close back inside the range.
    primary = _bars([10, 11, 14, 11, 10, 11, 16, 11, 10, 11, 11, 11, 16, 12], 300)
    primary[12]["high"] = 18
    comparison = _bars([22, 24, 29, 24, 22, 24, 27, 24, 22, 24, 24, 24, 24, 24], 300)
    end = START + 300 * len(primary)
    span = dict(start=START, end=end, timeframe="M5")
    feeds = {}
    references = {}
    for name, symbol, bars in (("primary", PAIR[0], primary), ("comparison", PAIR[1], comparison)):
        part = storage.write_partition("DUKASCOPY", FEED, symbol, "candles", "M5", "BID", bars)
        feeds[name + "_feed"] = dict(
            source=SOURCE, symbol=symbol, feed_id=FEED, price_basis="BID", dataset_id=part["id"]
        )
        references[name] = dict(
            **feeds[name + "_feed"],
            **span,
            calendar={"kind": "forex_weekly"},
            partitions=[{"id": part["id"], "sha256": part["sha256"]}],
        )

    root = "replay/sessions"
    session = await check(
        root,
        body=dict(
            **span, source=SOURCE, symbol=PAIR[0], views=[dict(view="comparison", symbol=PAIR[1], timeframe="M5")]
        ),
        status=201,
    )
    path = root + "/{session_id}"
    key = {"session_id": session["id"]}
    await check(path + "/checkpoint", key, body=dict(position=12, bookmarks=[2, 6]))
    await check(path, key)
    cutoff = end - 300
    query = f"?cutoff={cutoff}"
    await check(path + "/higher-timeframe", key, query + f"&hour_start={START}")
    for suffix in ("/structure-liquidity", "/crt", "/zones"):
        await check(path + suffix, key, query)
    receipt = await check(path + "/confluence", key, query)
    if receipt["status"] != "ALIGNED":
        raise AssertionError("Synthetic sweep lost confluence")
    await check(path + "/confluence", key, query + "&receipt_id=" + receipt["receipt_id"], body={})
    await check(path + "/confluence/receipts", key, query)

    await check(
        "indicators/calculate", body=dict(source=SOURCE, timeframe="M5", candles=primary, indicator="sma", period=3)
    )
    rules = dict(period=2, alignment_bars=0, tolerance_bps=0, relationship="POSITIVE")
    # The handler includes its frontier runtime in the JSON resource counters.
    with patch.object(smt_causal, "perf_counter", return_value=1.0):
        await check(
            "indicators/smt/strict",
            body=dict(**references, **rules, cutoff=cutoff, availability_mode="HISTORICAL_SIMULATION"),
        )
    result = await check(
        "indicators/smt",
        body=dict(**feeds, **rules, timeframe="M5", primary=primary, comparison=comparison),
    )
    event = next(e for e in result["events"] if e["status"] == "SMT_CONFIRMED")
    signal = {"event_key": event["event_key"]}
    path = "indicators/signals/{event_key}"
    await check(path, signal, "?status=SMT_CONFIRMED")
    await check(path + "/candles", signal, "?status=SMT_CONFIRMED")
    await check(path + "/plans", signal)


async def _backtest(check):
    from research_backend.app import storage

    bars = _bars([100] * 30, 60)
    bars[2].update(high=104, close=103)
    bars[3].update(high=106)
    ticks = []
    for bar in bars:
        for offset, field in enumerate(("open", "high", "low", "close")):
            second = bar["time"] + 15 * offset
            ticks.append(
                dict(
                    time=second,
                    time_ms=second * 1000,
                    source_order=len(ticks),
                    bid_units=bar[field],
                    ask_units=bar[field] + 1,
                    scale=1,
                )
            )
    storage.write_partition("DUKASCOPY", FEED, PAIR[0], "candles", "M1", "BID", bars)
    part = storage.write_partition("DUKASCOPY", FEED, PAIR[0], "ticks", None, "BID_ASK_UNITS", ticks)
    run = await check(
        "backtest/runs",
        status=201,
        label="quotes",
        body=dict(
            symbol=PAIR[0],
            source=SOURCE,
            timeframe="M1",
            start=START,
            end=START + 60 * len(bars),
            tick_dataset_id=part["id"],
        ),
    )
    await check("backtest/runs/{run_id}/trades/{trade_index}/quotes", {"run_id": run["id"], "trade_index": 0})


async def _begin_analysis(check, key):
    from research_backend.app.automation_template import starter

    strategy = await check("strategies/v1", body=starter(), status=201, label="recording")
    fields = ("version", "strategy_id", "version_id", "configuration_fingerprint")
    binding = dict(recording_id=key, **{field: strategy[field] for field in fields})
    await check("automation/compatibility", body=binding)
    await check("automation/policy", body={"revision": 0, "selection": None})
    run = await check("automation/runs", body=binding)
    values = {"key": run["id"]}
    for action in ("pause", "resume"):
        run = await check(
            "automation/runs/{key}/control",
            values,
            label=action,
            body=dict(action=action, generation=run["generation"]),
        )
    return values


def _advance(key):
    from research_backend.app import automation_worker

    # Step only the named simulation synchronously. Never start the supervisor.
    for _ in range(4):
        job = automation_worker.pending()
        if not job:
            return
        if job["id"] != key:
            raise AssertionError("Unexpected simulation in isolated store")
        automation_worker.advance(job)
    raise AssertionError("Unexpected simulation step count")


async def _compare(check, values):
    path = "automation/runs/{key}"
    scan = await check(path + "/compare", values, body={})
    _advance(scan["id"])
    result = await check(path, values)
    comparison = result["comparison"]
    if (
        result["run"]["status"] != "COMPLETE"
        or comparison["status"] != "COMPLETE"
        or comparison["equal"] != 11
        or comparison["missing"]
        or comparison["different"]
    ):
        raise AssertionError("Recording decisions diverged from completed scan")
    latest = result["items"][0]
    if latest["state"] != "TRIGGER_QUALIFIED":
        raise AssertionError("Expected a simulated gap retest")
    decision = "automation/decisions/{key}"
    key = {"key": latest["id"]}
    await check(decision, key)
    await check(
        decision + "/draft",
        key,
        body=dict(
            equity_usd="10000",
            pip_value_per_lot_usd="10",
            open_risk_pct="0",
            session_loss_pct="0",
            hypothesis="Synthetic gap retest holds for one minute.",
        ),
    )
    await check(decision + "/resolve", key, body=dict(kind="PASS", note="Synthetic review only"))


async def _recordings(check, stamp):
    from research_backend.app import automation_worker, db, strategy_routes, tick_capture, tick_history
    from research_backend.app import quote_recording as rec

    # Only synchronous storage primitives. No recorder, terminal, poller or recovery worker.
    now = START * 1000
    path = "market/recordings/{key}"
    with (
        patch.object(rec, "now_ms", lambda: now),
        patch.object(automation_worker, "now_ms", lambda: now),
        patch.object(automation_worker, "monotonic", return_value=1),
        patch.object(strategy_routes, "utc_now", return_value=stamp),
        patch.object(strategy_routes, "uuid4", side_effect=[UUID(int=7103), UUID(int=7104)]),
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(tick_capture, "time_ns", lambda: now * 1_000_000),
        patch.object(rec, "uuid4", side_effect=[UUID(int=7101), UUID(int=7102)]),
    ):
        sampled = rec.claim(rec.RecordingConfig(symbols=[PAIR[0]], minutes=1))
        sample = dict(
            symbol=PAIR[0], received_utc_ms=now, broker_ms=now, market_utc_ms=now, bid=100, ask=101, quality="CURRENT"
        )
        rec.append_batch(sampled, FEED, [sample], 0, False)
        rec.finish(sampled, "STOPPED")
        await check(path + "/samples", {"key": sampled})

        # Eight level minutes, a gap, and a retest. The final minute seals the preceding decision.
        bars = [(99, 100, 97, 99)] * 8 + [
            (100, 108, 100, 108),
            (106, 110, 105, 109),
            (105, 106, 103, 104),
            (104, 105, 103, 104),
        ]
        key = rec.claim(rec.RecordingConfig(symbols=[PAIR[0]], minutes=len(bars), mode="TICKS"))
        for i, bar in enumerate(bars):
            for half in range(2):
                now += 30_000
                window = tick_capture.next_window(key, now)
                quotes = []
                for offset, price in enumerate(bar[2 * half : 2 * half + 2]):
                    ms = window.cursor + offset * 15_000
                    bid = price / 100
                    quotes.append(tick_history.Tick(PAIR[0], ms, ms, ms + 1, 0, bid, bid + 0.0002, 0.0, 0, 0.0, 6))
                if tick_capture.commit(window, FEED, quotes) != (i < len(bars) - 1 or half == 0):
                    raise AssertionError("Unexpected synthetic recording boundary")
            if i == 0:
                simulation = await _begin_analysis(check, key)
            _advance(simulation["key"])
        values = {"key": key}
        await check(path, values)
        await check(path + "/ticks", values)
        await check(path + "/windows", values)
        query = "?symbol=" + PAIR[0]
        await check(path + "/candles", values, query)
        engine = "market/engine/sessions/{key}"
        await check(engine + "/frame", values)
        await check(engine + "/quality", values)
        drill = await check(engine + "/drill", values, query)
        await check(
            engine + "/drill",
            values,
            body=dict(
                symbol=PAIR[0],
                offset=0,
                digest=drill["digest"],
                choice="INSIDE",
                reasoning="Sixth bar closes within the preceding five-bar range.",
            ),
        )
        await _compare(check, simulation)


async def _paper_forward(check, stamp):
    """Run a synthetic paper desk over three committed windows, without any recorder or supervisor."""
    from research_backend.app import db, forward_store, tick_capture, tick_history
    from research_backend.app import quote_recording as rec
    from research_backend.tests.portfolio_fixture import LIMITS

    now = (START + 3600) * 1000

    def publish(bid):
        nonlocal now
        now += 15_000
        window = tick_capture.next_window(recording, now)
        observed = window.cursor + 100
        quote = tick_history.Tick(
            PAIR[0], observed, observed, now, 0, bid / 100000, (bid + 10) / 100000, 0.0, 0, 0.0, 6
        )
        if not tick_capture.commit(window, FEED, [quote]):
            raise AssertionError("Unexpected paper tape boundary")

    root = "paper/forward"
    path = root + "/{key}"
    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(rec, "now_ms", lambda: now),
        patch.object(rec, "uuid4", return_value=UUID(int=7105)),
        patch.object(tick_capture, "time_ns", lambda: now * 1_000_000),
        patch.object(forward_store, "now", lambda: now),
        patch.object(forward_store, "uuid4", return_value=UUID(int=7106)),
    ):
        recording = rec.claim(rec.RecordingConfig(symbols=[PAIR[0]], minutes=14, mode="TICKS"))
        publish(110000)
        account = await check(
            root,
            body=dict(
                command_id="fixture-create",
                name="Synthetic paper desk",
                recording=recording,
                mode="FORWARD",
                limits=LIMITS,
            ),
        )
        key = {"key": account["id"]}
        order = dict(symbol=PAIR[0], side="BUY", kind="MARKET", stop_points=100, target_points=200, expiry_seconds=120)
        await check(path + "/preview", key, "?revision=0", body=order)
        for action, bid, fields in (("ORDER", 110000, {"order": order}), ("HALT", 110030, {})):
            await check(
                path + "/commands",
                key,
                label=action,
                body=dict(
                    command_id="fixture-" + action,
                    action=action,
                    revision=0,
                    **fields,
                ),
            )
            publish(bid)
            if not forward_store.step(account["id"]):
                raise AssertionError("Expected synchronous paper ledger transition")
        rec.finish(recording, "STOPPED")
        detail = await check(path, key)
        await check(path + "/events", key)
        await check(path + "/audit", key, body={})
        review = await check(root + "/review", body={"runs": [account["id"]]})
        (trade,) = review["trades"]
        source = dict(run=account["id"], chain=detail["chain"], seq=trade["seq"])
        await check(
            root + "/review/lessons",
            body=dict(**source, revision=0, verdict="UNCERTAIN", note="Inspect the simulated spread and fill."),
        )
        studies = "paper/execution-studies"
        study = await check(studies, body=dict(**source, extra_slippage=1))
        reproduced = await check(studies + "/{digest}", {"digest": study["digest"]})
        if study["order_routing"] or reproduced != study:
            raise AssertionError("Paper execution study did not reproduce")


async def exercise(check, stamp):
    from research_backend.app import domain, main, storage

    root = Path(os.environ["TRADEFORGE_STORAGE"]).resolve(strict=True)
    if not storage.MARKET_DIR.resolve().is_relative_to(root):
        raise RuntimeError("Synthetic history escaped isolated storage")
    with (
        patch.object(storage, "utc_now", return_value=stamp),
        patch.object(main, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
    ):
        await _replay(check)
        await _backtest(check)
        await _recordings(check, stamp)
        await _paper_forward(check, stamp)
