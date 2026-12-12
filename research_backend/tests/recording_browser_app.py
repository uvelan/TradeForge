"""Offline quote source restricted to the isolated Playwright app."""
from time import time_ns

from research_backend.tests.evaluator_browser_app import app
from research_backend.app import recording_source


def controlled_quotes(symbols):
    stamp = time_ns() // 1_000_000
    return "fixture-only", [
        dict(symbol=symbol, received_utc_ms=stamp, broker_ms=stamp, market_utc_ms=stamp,
             bid=1.0812, ask=1.0814, quality="CURRENT") for symbol in symbols
    ]


recording_source.read_quotes = controlled_quotes
