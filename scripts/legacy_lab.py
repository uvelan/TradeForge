"""Synthetic quote tapes and manual foreground calculations on the disposable legacy store."""

from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID


async def chart_import(check, stamp):
    from datetime import date

    from research_backend.app import historical_csv, historical_import, storage

    day = date(2025, 1, 2)
    lines = ["Etc/UTC,Open,High,Low,Close,Volume"]
    lines.extend(f"{day}T00:{minute:02}:00+00:00,1.10001,1.10003,1.1,1.10002,12500" for minute in range(10))
    payload = ("\n".join(lines) + "\n").encode()
    with (
        patch.object(historical_csv, "utc_now", return_value=stamp),
        patch.object(storage, "utc_now", return_value=stamp),
    ):
        await check(
            "forex/candles",
            query=f"?symbol=GBPUSD&day={day}",
            files={"file": (historical_csv.source_name("GBPUSD", day), payload, "text/csv")},
        )
        start = 1735776000
        feed = historical_import.FEED
        for symbol in ("EURUSD", "GBPUSD"):
            rows = [
                dict(time=t, open=1.2, high=1.2, low=1.2, close=1.2, volume=1, available_at=t + 300)
                for t in (start, start + 300)
            ]
            storage.write_partition("DUKASCOPY", feed, symbol, "candles", "M5", "BID", rows)
        inventory = await check("forex/coverage", query=f"?start={day}&end=2025-01-03", label="fixture")
        binding = inventory["hours"][0]["chart_selections"][0]
        await check(
            "forex/chart",
            query=f"?symbol=EURUSD&start={start}&end={start + 600}&feed_id={feed}&pin={binding['EURUSD']}",
        )


async def exercise(check, stamp):
    from research_backend.app import (
        db,
        domain,
        historical_import,
        lab_worker,
        portfolio_store,
        storage,
        strategy_routes,
    )
    from research_backend.tests.portfolio_fixture import LIMITS, install

    await chart_import(check, stamp)
    counter = iter(range(100, 500))

    def unique():
        return UUID(int=next(counter))

    with (
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(historical_import, "utc_now", return_value=stamp),
        patch.object(storage, "utc_now", return_value=stamp),
        patch.object(portfolio_store, "time_ns", return_value=1767325800000000000),
        patch.object(portfolio_store, "uuid4", side_effect=unique),
        patch.object(strategy_routes, "uuid4", side_effect=unique),
        patch.object(strategy_routes, "utc_now", return_value=stamp),
        patch.object(lab_worker, "now", return_value=1767325800000),
    ):
        windows = []
        for hour in (8, 9):
            day = datetime(2025, 1, 9, hour, tzinfo=UTC)
            install(day=day)
            start = int(day.timestamp() * 1000)
            config = dict(
                name="Synthetic window",
                command_id=unique().hex,
                symbols=["EURUSD"],
                start_ms=start,
                end_ms=start + 750000,
                limits=LIMITS,
            )
            session = await check("paper/portfolios", body=config, label=str(hour))
            key = {"key": session["id"]}
            windows.append(key["key"])
            path = "paper/portfolios/{key}"
            if hour == 8:
                order = dict(
                    symbol="EURUSD", side="BUY", kind="MARKET", stop_points=100, target_points=200, expiry_seconds=45
                )
                await check(path + "/preview", values=key, body=order, query="?revision=0")
            for rev in range(13):
                await check(
                    path + "/commands",
                    values=key,
                    label=f"{hour}-{rev}",
                    body=dict(command_id=unique().hex, revision=rev, action="ADVANCE", seconds=60),
                )
            await check(path, values=key, label=str(hour))
            await check(path + "/audit", values=key, body={}, label=str(hour))
        event_session = await check("paper/portfolios", body=dict(config, command_id=unique().hex), label="event")
        key = {"key": event_session["id"]}
        await check(
            path + "/commands",
            values=key,
            label="order",
            body=dict(command_id=unique().hex, revision=0, action="ORDER", order=order),
        )
        events = await check(path + "/events", values=key)
        await check(path + "/events/{seq}", values={**key, "seq": events[0]["seq"]})
        study = await check("forex-lab/library", label="select")
        version = await check("strategies/v1", body=study[0], status=201, label="study")
        recipe = {
            "name": "Gap study",
            "versions": [version["version_id"]],
            "risk_bps": [25, 50],
            "minimum": 1,
            "train": 1,
            "sessions": windows,
        }
        item = await check("forex-lab/studies", body=recipe)
        target = {"key": item["id"]}
        path = "forex-lab/studies/{key}"
        for revision, action in enumerate(("PAUSE", "RESUME")):
            await check(path + "/control", values=target, body=dict(action=action, revision=revision), label=action)
        for _ in range(40):
            if not lab_worker.step():
                break
        else:
            raise AssertionError("Fixture did not converge")
        result = await check(path, values=target)
        if result["job"]["status"] != "COMPLETE":
            raise AssertionError("Incomplete synthetic study")
        await check(path + "/verify", values=target, body={})
        await check(path + "/trials/{index}/{candidate}", values={**target, "index": 0, "candidate": "C01"})
        trade = result["report"]["trades"][0]
        await check(
            path + "/similar",
            values=target,
            body={
                k: trade[k] for k in ("strategy", "symbol", "side", "opened", "spread", "stop_points", "target_points")
            },
        )
        await check(
            path + "/lessons",
            values=target,
            body=dict(
                revision=0,
                digest=result["digest"],
                subject=trade["id"],
                note="Review spread",
                tags=["spread"],
                disposition="REVISE",
            ),
        )
        await check("forex-lab/notices/{number}/ack", values={"number": 1}, body={})
        await check("forex-lab/watch", body=dict(revision=0, config=None))
