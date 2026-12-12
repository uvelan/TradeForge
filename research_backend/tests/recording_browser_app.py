"""Offline quote source restricted to the isolated Playwright app."""
from time import time_ns

from research_backend.tests.evaluator_browser_app import app
from research_backend.app import recording_source, tick_history


def controlled_quotes(symbols):
    stamp = time_ns() // 1_000_000
    return "fixture-only", [
        dict(symbol=symbol, received_utc_ms=stamp, broker_ms=stamp, market_utc_ms=stamp,
             bid=1.0812, ask=1.0814, quality="CURRENT") for symbol in symbols
    ]


recording_source.read_quotes = controlled_quotes


def controlled_ticks(symbols, start, end, expected_feed):
    from research_backend.app.tick_history import Tick

    # Two equal events at every 250 ms boundary, including overlapping re-reads.
    received = time_ns() // 1_000_000
    ticks = [Tick(symbol, stamp, stamp, received, ordinal, 1.0812, 1.0814, 0., 0, 0., 6)
             for stamp in range((start+249)//250*250, end, 250)
             for symbol in symbols for ordinal in range(2)]
    return "fixture-only", ticks


tick_history.read_ticks = controlled_ticks
