# TradeForge integration report

The new Agents workspace is available from Forex and India. It combines seven monitored services in Forex and six in India. It uses the existing paper, trial, ranking, shadow, validation, activation and SMT evidence. No new autonomous trading authority was introduced.

## Workstreams and outcomes

| Feature | Market | Data source | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Worker telemetry | FX, NSE, BSE | Existing workers and local receipts | Scope by venue and separate monitoring from execution | New GET routes expose health, bounded history, current paper sessions, review progress and chart inputs | PASS | [Agents](AGENTS_WORKSPACE.md) |
| Agent UI | Both | Local API plus isolated worker fixture | Inspect a decision and its exact chart | Verified 22 events, two paper sessions, one open protocol and two frozen charts in the disposable sample | PASS | test_agents.py and agents.spec.ts |
| Terminal | FX | Connected MT5 demo, Dukascopy and archived prices | Preserve instrument, UTC timing and precision | Checked eight broker symbols at four intervals, four price modes, all sidebar destinations and terminal tabs | FIXED AND VERIFIED | [Forex walkthrough](FOREX_SCREEN_AUDIT.md) |
| Studies | Both | Historical and deterministic inputs | Preserve reference calculations and exclude unconfirmed inputs | 34 study IDs covered at varying levels. Fixed MT5 timing, replay seeds, partial inputs and projection precision | FIXED AND VERIFIED | [Chart report](CHART_INDICATOR_VALIDATION.md) |
| Scoring | Both | Persisted and simulated candidate records | Explain selection, eligibility and cost | Research score and eligibility displayed separately, including exclusions and sparse evidence | FIXED AND VERIFIED | [Scoring report](SCORING_ALERTS_VALIDATION.md) |
| Alerts | Both | Closed-bar replay and isolated recording | Reject duplicates, stale quotes and unverified cash sessions | Nine recording rules matched 225,405 independent comparisons. Lifecycle and notification transport checked separately | FIXED AND VERIFIED | [Alert report](SCORING_ALERTS_VALIDATION.md) |
| Live delivery | Both | External services | Observe open-market ticks, exchange entitlements and desktop delivery | Stale Friday MT5 quotes. No authenticated Kite stream or real desktop notification delivered | BLOCKED | Broker probe and recording tests |

## Implementation map

- The primary implementation integrated navigation, telemetry, frozen chart inputs, timeline, strategy filters, performance, validation progress and the responsive layout. Source files include `workspaceMenu.ts`, `App.tsx`, `markets/IndiaPages.tsx`, `markets/MarketDesk.tsx`, `Agents.tsx`, `AgentHistory.tsx`, `agentEvidence.ts`, `agents.css`, backend `agents.py` and `markets/routes.py`.
- Parallel chart work covered `components.tsx`, `chartViews.tsx`, `PriceView.tsx`, `priceProjection.ts`, `indicators.tsx`, `markets/Chart.tsx`, `markets/replayIndicators.ts` and backend `markets/chart_research.py`. The broker recheck added a minute-window guard in `market.py` and readable stale durations in `BrokerHeartbeat.tsx`.
- Parallel alert work covered `AgentRanking.tsx`, `markets/Alerts.tsx`, `markets/priceAlerts.css`, `agent_rank.py`, `markets/capture.py`, `markets/desk.py` and `markets/price_alerts.py`. `method_index.jsonl` was regenerated from the final frontend controls and backend lesson sources.
- The integrated review exercised the existing browser and Python suites alongside new tests for telemetry, per-venue persistence, chart projections, replay studies, broker timing, price thresholds and stale-data recovery. The opt-in archive comparison is in `research_backend/tests/verify_recording_alert_archive.py`.

## Local visual evidence

Screenshots stay outside version control. Paths are relative to `storage/agents-audit`.

- `agents-1920.png`, `agents-1440.png`, `agents-1280.png`, `agents-1024.png`, `agents-768.png` and `agents-390.png` show the monitored workspace at six widths.
- `simulated-1440-Overview.png` and `simulated-390-Decisions.png` show the labeled, isolated paper-worker exercise. Other simulated screenshots cover strategies, learning, live activity and performance.
- `broker-Candlestick.png`, `broker-Line.png`, `broker-Renko.png` and `broker-Point & Figure.png` show the local MT5 connection. The `jpy-`, `NSE-` and `BSE-` files show the archive checks.

## Interpretation

A passing navigation check does not establish live provider access. No unattended multi-week learning, live order placement or external delivery was attempted. Research performance covers loaded evidence and cannot establish future returns. The 100-cycle navigation check returned to zero active subscriptions after leaving the chart. No before-and-after speedup was measured.

## Verification results

- The production build passed TypeScript and Vite. Vite reported non-fatal module directive warnings from dependencies. All six Learning Journal control checks and 93 Vitest tests passed. The generated method index passed its consistency check with 2,937 entries.
- The two full Chromium shards passed 193 of 194 and 183 of 183 tests. The only failing scenario exposed the missing exchange context on India’s Agents page. The corrected 41-destination Journal walkthrough passed together with 13 related tests on rerun. A separate 19-case run verified MT5 recovery, streaming, navigation and layout. These runs overlap.
- The four focused telemetry tests passed with exact ID verification. A separate 48-case group passed across broker contracts, curriculum, Agents and thresholds. The isolated walk-forward reservation test and all six tests in its module passed on rerun after one transient blocked reservation in a concurrent run. No evaluation deadline or risk guard was relaxed.
- The broad Windows Python run recorded 3,782 passes, 13 failures, 33 setup errors and three skips. It excluded the price alert module while that file was being restored. Its 18 cases passed separately. The broad process had loaded an earlier Journal index and alert schema. Other failures included Git subprocess errors and a supervisor startup timeout. A fresh run of all 12 affected modules passed all 163 tests. The counts overlap and do not represent a single clean full run.
- Two qualification scripts cleared the process environment and dropped empty Git configuration values in Windows subprocesses. Both now isolate only TradeForge profile settings. A nine-case regression ran the qualification checks followed by Git-dependent tests in the same process and passed. See `environment.log`.
- Both initially skipped numerical archive checks passed using the pinned EURUSD and GBPUSD CSV and Parquet sources. The remaining skipped test requires a POSIX named pipe, unavailable on Windows. See `t10.log` and `tests/test_terminal.py`.
- The connected MT5 check used 599 completed one-minute inputs per instrument. Independent EMA and RSI calculations matched all 16 terminal readings across eight instruments. The newest unconfirmed minute stayed excluded. See `real-series.log`.

## Independent review

Two independent reviews covered data integrity and browser behavior. The follow-up fixes keep withdrawn signals out of loaded history, preserve per-stream pagination and retain immutable receipts as polling advances. Selection alerts now compare newly visible rankings with published evidence. The recording view keeps pending triggers available beyond 200 completed rules and handles a fresh trigger on the final poll. The performance filter switches to the baseline when its selected variant leaves the window. Active review lookups use an indexed key range.

Local checks after these fixes passed 57 Python tests, 95 Vitest tests, six Journal inventory checks, seven Chromium scenarios and the production build. These counts overlap the earlier verification runs.
