# Chart and indicator verification

The archived quote check used the MetaQuotes demo feed for 1 October 2026. TradeForge verified the daily Parquet checksums and the bid/ask ordering. Each pair contributed 600 one-minute bid candles from 06:00 to 16:00 UTC. Chromium received those saved prices through a replay transport with an explicit broker clock and a frozen cutoff. No live connection or market orders were involved.

## Price charts

| Feature | Market | Data Source | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Candlestick | FX | Archived MT5 | Exact open, high, low, close and time | Matched 2,400 candles in the browser | PASS | archive.spec.ts |
| Line | FX | Same archive | Original close at each time | Matched 2,400 closes | PASS | archive.spec.ts |
| Renko | FX | Same archive | First 14 completed ranges determine box size, two-box reversal | 845 bricks matched, including source indices and 4 prefix lengths per pair | FIXED AND VERIFIED | independent.mjs and priceProjection.test.ts |
| Point & Figure | FX | Same archive | Three-box reversal, per-level input time | 917 levels across 124 columns matched | FIXED AND VERIFIED | independent.mjs and priceProjection.test.ts |
| Incomplete candle | FX and India | Fixed replay inputs | No incomplete contribution to projections or indicator calculations | Partial input skipped, subsequent values preserved | FIXED AND VERIFIED | priceProjection.test.ts, replayIndicators.test.ts and test_equity_research.py |
| Fractional tick and long moves | FX | Fixed 3- and 5-decimal inputs | Reject nonrepresentable sizes and cap work | Precision error and 30,000-step guard exercised | PASS | priceProjection.test.ts |
| Three-decimal prices | USDJPY | BI5 and connected MT5 demo | Compare minute closes and quote | 60 archived closes matched. Final MT5 snapshots matched the last Friday bid | PASS | FOREX_SCREEN_AUDIT.md |
| NSE and BSE charts | India | Archived RELIANCE Yahoo responses via test adapter | Compare all four modes | Displayed both venues and distinct prices | PASS | FOREX_SCREEN_AUDIT.md |
| Open-market stream | FX and India | Live providers | Fresh broker changes | Weekend quotes were stale and no authenticated Kite feed was available | BLOCKED | FOREX_SCREEN_AUDIT.md |

| Pair | ATR box in ticks | Renko bricks | Point & Figure levels | Columns | Daily SHA-256 prefix |
| --- | ---: | ---: | ---: | ---: | --- |
| EURUSD | 15 | 260 | 275 | 30 | fe956bb93e |
| GBPUSD | 19 | 229 | 244 | 32 | c66a8f9ea1 |
| AUDUSD | 13 | 168 | 193 | 32 | 93e7a79513 |
| NZDUSD | 11 | 188 | 205 | 30 | 5397c668d3 |

Automatic box sizing now accumulates integer ticks before rounding. Point & Figure symbols center on their projected target prices. The pointer selects the nearest level in a column. Terminal studies stay on the original time bars and a message explains how to see them in Candlestick or Line. The replay check switched all four modes, zoomed and panned on synthetic levels and returned to the native chart.

## Study inventory

The terminal catalog has 28 IDs. The connected chart API shares 17 of these and adds six volume studies, for **34 distinct IDs**. A pass covers the assertion named in that row. A successful catalog evaluation alone does not certify every parameter or visual state.

| Feature | Market | Data Source | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| sma, wma, bollinger, donchian, roc | FX | Archived M1 | Independent final reference values | Average, weighted mean, upper band, lower channel and percentage change agreed | PASS | check.py |
| ema, atr, macd, rsi | FX | Archived M1 | Same replay values and warm-up as backend | Every emitted point matched within 1e-8 after price scaling | FIXED AND VERIFIED | archive.spec.ts, replayIndicators.test.ts |
| EMA and RSI timing | FX | Archived M1 and controlled MT5 clock | Map UTC results to the matching broker bar | Resolved three hours of missing results, excluded the forming bar | FIXED AND VERIFIED | broker-chart-indicators.spec.ts |
| swings, natr, adx, stochastic, stochrsi, cci, keltner, supertrend | FX | Archived M1 | Finite outputs and stable confirmed prefix | Passed at default period and period 7, as did the other nine period studies | PASS | check.py, test_indicators.py |
| previous_day, previous_week, session_asia, session_london, session_new_york, midnight_open | FX | Archived M1 and bounded fixtures | Return the requested study and respect coverage | All six returned their IDs. A ten-hour slice cannot establish a prior week or every session | PASS | check.py, test_indicator_engine.py and test_indicator_coverage.py |
| market_structure, liquidity_sweeps, fair_value_gap, order_blocks | FX | Archived M1 and rule fixtures | Evaluate with causal inputs | All four returned their IDs. Structure, liquidity, gap and order block rule tests passed | PASS | check.py, test_market_structure.py, test_liquidity.py, test_fvg.py and test_order_blocks.py |
| candle_range_theory | FX | 120 archived M5 bars per pair | Aggregate H1 reference bars | Ten formations returned for each pair with UNVERIFIED_MARKET_SCHEDULE warning | PASS | validate_more.py and test_crt.py |
| vwap, anchored, obv, mfi, cmf, profile | FX and NSE | Archived M5 quote counts and controlled trade volume | Independent formulas for five studies, volume conserved across profile bins | All four FX proxies agreed. NSE fixture matched known readings and rejected missing volume, partial bars and invalid anchors | FIXED AND VERIFIED | validate_more.py and test_equity_research.py |

Quote counts are a proxy for volume. They do not establish traded quantities. The checks did not exhaust every combination of chart, indicator, timeframe, device and feed.

## Reproduction

The repository tests include the projection, replay, equity volume and MT5 cutoff regressions. The local verification folder `storage/agent-chart-check` contains the separate historical harness, raw comparison summaries in `archive.log` and `more.log`, and screenshots `Candlestick.png`, `Line.png`, `Renko.png` and `Point&Figure.png`. Private quote archives and generated evidence stay local.

The two focused pytest groups in `indicators.log` and `extra.log` passed 205 and 142 tests respectively. Vitest passed 14 tests across price projection, candle synchronization and replay indicators. These are focused runs and can overlap broader suite results.

Chromium passed all 30 cases across the broker, indicator engine, live refresh and settings suites, including 390px and 1440px settings panels. All four archived pair replays passed separately. See `focused.log` and `verified.log`.

The first 100-cycle StrictMode navigation test lost the page execution context during concurrent development. The same test passed with Vite hot updates disabled in an isolated test harness. Across one-, two- and four-chart layouts, 688 chart instances were created, 687 disposed and one remained mounted at the end. After leaving the chart, all measured chart, subscription, observer, listener, timer and frame counts reached zero. See `strictAgain.log`.
