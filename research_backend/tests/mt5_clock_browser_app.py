"""Disposable browser fixture. Only MT5 reads and clocks are substituted."""
from .evaluator_browser_app import app  # enforces temporary storage and blocks the native terminal
from .test_mt5_time_domains import FEED, RULES, bar, clock, paired, stamp
from research_backend.app import indicator_history, indicator_routes, main

CLOSE = stamp("2026-12-09T10:30")
NATIVE = CLOSE + 7200
OPEN = stamp("2026-12-09T07:00")
indicator_routes.datetime = clock(CLOSE+4)
indicator_routes.time_ns = lambda: (CLOSE-20)*10**9
indicator_routes.MONITOR_INTERVAL_SECONDS = .2
indicator_routes.mt5_live_feed_id = lambda: FEED
indicator_routes.mt5_rates = paired(NATIVE)
indicator_history.datetime = clock(OPEN-7200+900)


def history(symbol, timeframe, start, end, provenance):
    assert (start,end)==(OPEN,OPEN+60)
    provenance.update(feed_id=FEED,price_basis="BID")
    return [bar(OPEN,1.23450)]


indicator_history.mt5_reference_candles = history
main.mt5_symbols = lambda: [dict(name=s,description=s) for s in ("EURUSD","GBPUSD","AUDUSD")]


def market(symbol,timeframe,limit,*,include_latest,provenance):
    provenance.update(feed_id=FEED,price_basis="BID",timestamp_policy="UNVERIFIED_TIMESTAMP_DOMAIN")
    if symbol=="AUDUSD":
        return [bar(OPEN+i*60,1.2345+i/100000) for i in range(12)]
    return paired(NATIVE)(symbol,timeframe,limit,provenance=provenance)+[bar(NATIVE,12)]


main.mt5_rates=market
