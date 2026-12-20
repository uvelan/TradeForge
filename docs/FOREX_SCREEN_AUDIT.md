# Forex screen audit

The local Chromium walkthrough used a disposable profile with saved market partitions. The initial archive load copied only dataset rows whose underlying files matched their stored SHA-256 values. The API returned non-synthetic Dukascopy bid history for EURUSD M5 and GBPUSD M1. The walkthrough opened every sidebar destination, every top-level terminal tab and all four price modes. It recorded no uncaught page errors, failed API responses or horizontal page overflow on the final run. This is a navigation and data-path check. Separate regression tests exercise the listed interactions.

| Feature | Market | Data source | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Overview | FX | Local API and archives | Display workspace and readiness | Page and summary loaded | PASS | browser.json, forex-recovery.spec.ts |
| Market Terminal | FX | EURUSD saved M5 | Render four views with original prices | Candlestick, Line, Renko and Point & Figure displayed | PASS | verified.log and mode screenshots |
| Three-decimal pricing | FX | Saved USDJPY BI5 | Preserve the correct hourly labels and bid precision | 3,518 ticks imported. All 60 M1 closes matched the recorded reference. The chart displayed 162.002 | PASS | yen.log, yen-ui.log and jpy-* screenshots |
| Signal Explorer and SMT | FX | Saved prices and test fixtures | Open explorer, handle missing peer and restore signal links | Explorer and Evidence tab loaded. Cross-pair and navigation checks passed | PASS | forex-workspace.spec.ts, market-workspaces.spec.ts |
| Watchlist and order book | FX | Saved profile | Keep saved instruments separate from live depth | Screen loaded without inventing quotes | PASS | verified.log |
| Broker history, spread and status | FX | Connected MetaQuotes demo terminal | Read bid, ask and depth capability, reject lagging minute history | All eight instruments returned ordered bid/ask quotes and supported depth. All 32 final time series ended at the corresponding last bid. Quotes were marked stale | FIXED AND VERIFIED | broker-final.json, mt5-final.log, test_market_contracts.py |
| New live ticks and depth changes | FX | Connected broker | Verify a fresh open-market observation | Weekend closure. Friday's prices could be read, but no new market movement was observed | BLOCKED | mt5-final.log |
| Trade Planner | FX | Local profile and regression fixtures | Open and restore exact plan revision | Opened, including missing-revision guard | PASS | market-workspaces.spec.ts |
| AI Review Center | FX | Local profile | Open the review workflow without a remote submission | Screen opened | PASS | browser.json |
| Strategy Lab and Strategy Builder | FX | Local API | Open laboratory and editor | Both screens opened | PASS | browser.json |
| Forex Lab, Recordings and Paper trading | FX | Local research profile | Load tabs with no automatic submission | All opened. Frozen paper chart checks passed | PASS | verified.log, paper-charts.spec.ts |
| Connected markets | FX | Local desk and isolated browser tests | Open desk, preserve venue, recover missing data | Navigation, queue and venue boundaries passed | PASS | connected-markets.spec.ts, market-workspaces.spec.ts |
| Learning Journal and Trade Journal | FX | Local index | Load pages and resolve frontend controls | Control inventory rebuilt and matched | FIXED AND VERIFIED | unit-final.log |
| Data Library | FX | Saved partitions and uploaded BI5 | Open and read historical data | Archive read and isolated USDJPY import passed | PASS | browser.json, yen.log |
| Settings | FX | Local browser state | Open and retain workspace choices | Loaded. Workspace persistence tests passed | PASS | browser.json, market-workspaces.spec.ts |
| Agents | FX and India | Running workers and fenced simulated books | Inspect registry, filters, decisions and review progress | Six widths and populated mobile and desktop states checked | PASS | agents.spec.ts, test_agents.py, filled.log |
| Agent ranking and alerts | FX and India | Local evidence and simulations | Explain exclusions and manage thresholds | Focused checks passed | FIXED AND VERIFIED | SCORING_ALERTS_VALIDATION.md |
| Exchange chart comparison | NSE and BSE | Saved RELIANCE Yahoo minute responses through a browser route adapter | Display four modes for each exchange without mixing prices | 121 NSE and 108 BSE candles after excluding the last observation. Latest closes ₹1,260.60 and ₹1,259.30 | PASS | india.log, NSE-* and BSE-* screenshots |
| Provider access | FX and India | External providers | Verify new data and delivery | Fresh Dukascopy request returned 502. Authenticated Indian exchange streams and external notifications remain unverified | BLOCKED | Archive checks used local files |

## Evidence and boundaries

Local artifacts live in `storage/agents-audit`. The UI walkthrough used `verified.cjs` and the isolated Vite origin on port 18332. The first run on a different origin rejected an SMT POST. Setting the test server's expected origin fixed the harness without changing application permissions. `browser.json` includes the route responses and page summaries.

The USDJPY input and reference were `USDJPY.bi5` and `fx_shared_hour.csv` from `storage/runtime/provider-check-20261216`. The test used 16 December 2026 from 04:00 to 04:59 UTC. The Indian checks used the archived RELIANCE.NS and RELIANCE.BO responses from that directory. They test rendering, not Kite credentials or exchange entitlements. The MT5 archive checks in the separate chart report cover additional pairs.

## Connected terminal check

The local MT5 connection supplied 120 bars per instrument and interval on M1, M5, H1 and D1 for EURUSD, GBPUSD, USDJPY, AUDUSD, NZDUSD, USDCHF, USDCAD and XAUUSD. The probe checked ordered timestamps, OHLC bounds, bid and ask ordering, synthetic flags and the returned depth capability. The last bar is unconfirmed. All 3,840 bars in the final run passed those structural checks. The four chart types also rendered for MT5 EURUSD M5 in Chromium.

The browser then switched between those eight instruments with EMA(20) and RSI(14) enabled. Each evaluation carried 599 completed M1 bars. Independent calculations matched all 16 final readings within 0.0000001 for EMA and 0.000001 for RSI. The last input opened on 18 December at 21:58 UTC for the seven currency pairs and 20:58 UTC for gold. See `real-series.log`, `real-USDJPY-studies.png` and `real-AUDUSD-studies.png`.

AUDUSD and USDCAD initially returned M1 windows whose final close differed from the latest tick and the longer intervals. Both matched on a second read. The minute loader now checks whether the latest native bid tick falls after the returned minute window on the known MetaQuotes demo clock. It retries once, then refuses a still-lagging response. It never patches a bar with a quote. The regression exercises both recovery and refusal. A price difference alone cannot establish a lag, and no exact tick-to-candle match is required while a candle is forming.

No real orders, broker setting changes or external message deliveries were part of the audit. Nested workflows without corresponding test evidence, live recovery under actual network loss and long-running paper outcomes remain unverified.
