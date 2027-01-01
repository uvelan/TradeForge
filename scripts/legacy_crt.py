"""Deterministic, generated FX partitions and dormant registration files only."""

import json
import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch


def partitions(root):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from research_backend.app import three_candle_backtest as engine

    root.mkdir(parents=True)
    parts = []
    for symbol, base in (("EURUSD", 110000), ("GBPUSD", 120000)):
        for offset in range(3):
            moment = datetime(2025, 1, 6, tzinfo=UTC) + timedelta(days=offset)
            day = str(moment.date())
            path = root / f"{symbol}-{day}.parquet"
            times = [int(moment.timestamp()) * 1000 + i * 60000 for i in range(1440)]
            prices = [base + i % 27 for i in range(1440)]
            pq.write_table(pa.table(dict(ms=times, bid=prices, ask=[p + 2 for p in prices])), path, compression=None)
            parts.append(
                dict(
                    day=day,
                    symbol=symbol,
                    file=path.name,
                    rows=len(prices),
                    sha256=sha256(path.read_bytes()).hexdigest(),
                )
            )
    manifest = dict(feed=engine.DEMO, broker_clock="Europe/Helsinki", basis="bid/ask integer 1e-5", partitions=parts)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")


async def exercise(check, stamp):
    from research_backend.app import crt_forward
    from research_backend.app import three_candle_backtest as engine

    async def visit(route, **kw):
        return await check("three-candle-crt/" + route, **kw)

    root = Path(os.environ["TRADEFORGE_STORAGE"]) / "synthetic-crt"
    archive = root / "quotes"
    partitions(archive)
    req = dict(symbol="EURUSD", start="2025-01-08", end="2025-01-08")
    with (
        patch.object(engine, "ARCHIVE", archive),
        patch.object(crt_forward, "now", return_value=datetime.fromisoformat(stamp)),
        patch.object(crt_forward, "root", return_value=root / "dormant"),
    ):
        await visit("sessions", body=req)
        await visit("backtest", body=dict(req, frames="H4/M15"))
        await visit("phase7", body=req)
        await visit("ny-reversal", body=dict(req, first_hour=7, smt_reference="session"))
        # These handlers only publish local registration and stop receipts.
        # The app lifespan that runs the monitor is never entered.
        previous = await visit("forward")
        if previous["runs"] or previous["policy"]["live_execution"]:
            raise AssertionError("Expected an empty test profile")
        saved = await visit("forward/start", body={})
        closed = await visit("forward/stop", body=dict(run=saved["run"]))
        if not closed["stopped"] or any(f["cases"] for f in closed["feeds"].values()):
            raise AssertionError("Expected a dormant registration without evaluations")
