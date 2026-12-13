"""Synthetic BI5 files pass through the real source importer and quote verifier."""

import lzma
import struct
from datetime import UTC, datetime

from research_backend.app.historical_import import import_bi5

DAY = datetime(2025, 11, 13, 13, tzinfo=UTC)
BASE = int(DAY.timestamp() * 1000)
BARS = [(109900, 110000, 109700, 109900)] * 8 + [
    (110000, 110800, 110000, 110800),
    (110600, 111000, 110500, 110900),
    (110500, 110600, 110300, 110400),
    (110400, 110500, 110300, 110400),
    (110600, 110800, 110600, 110700),
]
LIMITS = {
    "capital_cents": 1_000_000,
    "trade_bps": 50,
    "portfolio_bps": 150,
    "daily_bps": 200,
    "drawdown_bps": 500,
    "leverage": 30,
    "spread_points": 30,
    "slippage_points": 0,
    "fee_cents_per_lot": 0,
}


def install(symbol="EURUSD", ticks=None, day=DAY):
    if ticks is None:
        ticks = [(i * 60000 + j * 15000, p, 10) for i, bar in enumerate(BARS) for j, p in enumerate(bar)]
    payload = lzma.compress(
        b"".join(struct.pack(">IIIff", stamp, bid + spread, bid, 1, 1) for stamp, bid, spread in ticks)
    )
    return import_bi5(payload, symbol, day, day.hour)


def seed():
    install()
    install("GBPUSD")
    return {"start": BASE, "end": BASE + 750000}
