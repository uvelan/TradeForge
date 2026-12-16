# TradeForge workspace audit and page designs

This is the Phase 1 baseline. See [Phase 2 daily research](PHASE_2_DAILY_RESEARCH.md) for automatic yfinance downloads, persisted runs, versioned decisions, verification and current limitations.

## Why India looked like one page

The market switch in App.tsx mounted the complete application shell for Forex and a standalone MarketWorkspace for India. India had working tools inside MarketDesk tabs, but the switch bypassed the sidebar, dashboard, planner and journal navigation. Some Forex pages assume currency pairs, pip sizes, UTC sessions and Forex-specific plan references. Reusing those assumptions for equities would show misleading results.

The frontend now shares one ten-item menu. Choose India, then NSE or BSE in the top bar. The workspace reopens the last page for that exchange. New users land on Overview. Existing desk shortcuts, exchange-specific watchlists, saved tabs, compact mode, Kite callbacks and the isolated preview remain available. The menu opens from the top left on small screens. The stock strip changes the research instrument. Portfolio research may use several stocks.

## What each page can do

| Page | Forex | India in this design | Remaining work |
|---|---|---|---|
| Overview | Existing dashboard and chart entry points | Selected stock, saved minute sessions, recordings, rule count, recent minute chart or imported daily closes, research shortcuts and quote controls | Add timestamped breadth, portfolio exposure and session-aware freshness to both dashboards. |
| Market Terminal | Existing currency charts, drawings, replay and connected desk | Feed and watchlist snapshots, recordings, replay, chart studies and read-only broker inspection | Bring the full chart layout, drawings, synchronized timeframes and saved views to cash charts. Map calendar breaks, tick sizes and corporate actions. |
| Signal Explorer | Existing signal filters, evidence and replay links | Saved-market or Kite screens, sector and fundamental filters, research and replay | Add durable India signal IDs, point-in-time signal history, plan handoff and comparable scoring. Preserve unavailable inputs as missing. |
| Trade Planner | Existing versioned Forex decisions | Per-stock local draft, long or intraday short scenario, INR capital, risk budget, entry, stop, target, cash-limited whole shares, journal save and review handoff | Add server-side revisions, evidence links, pass decisions, fees, price increments and instrument restrictions. Estimates exclude gaps and costs. |
| AI Review Center | Existing Forex plan review | Select an eligible minute session and decision candle, inspect closes through that cutoff, carry planner notes into evidence checks, optionally use the existing local model and screenshot review | Add review by immutable plan revision, daily evidence, linked outcomes and model readiness. Supplied notes and screenshots can contain future information. |
| Strategy Lab | Existing historical research plus Yahoo daily tests | Cash portfolio, dated selection, holdout reports, simulated forward accounts and the same daily test as Forex | Add comparable saved daily runs, realistic asset-specific costs, walk-forward reports and downloadable evidence. |
| Strategy Builder | Existing Forex editor and evaluator | Dedicated stock rule editor, versions, structure filters, optional local model draft and transfer into the cash lab | Align visual rule editing and feature validation across engines. Version cash rules before leaving the editor. Cash rules do not run on the daily SMA dataset. |
| Learning Journal | Existing journal and filters | Add a lesson, read saved plans, studies and paper records with exchange-prefixed titles, page through results and open original notes | Add structured market, exchange, symbol and decision IDs. The current journal is shared. Prefix filtering can miss legacy notes or show empty intermediate pages. |
| Data Library | Existing datasets and replay plus Yahoo daily CSV | Daily import, saved minute history via Replay, resumable downloads, cross-checks and practice tools | Add an instrument catalog, licensed retrieval, gap diagnostics, adjustment metadata and durable storage with independent datasets for each interval. |
| Settings | Existing Forex configuration | Kite credentials, automatic login callback, per-exchange availability and calendar controls | Add a consistent provider status view, shared display preferences, storage management and actionable model diagnostics. |

## Yahoo Finance and backtesting

1. Select a stock on NSE or BSE, or choose one of the seven supported Forex pairs in the Yahoo Finance panel.
2. Open **Data Library → Yahoo Finance → Open Yahoo history**. Check the instrument, set the date range and use Daily. [Yahoo's download guide](https://help.yahoo.com/kb/SLN2311.html) describes its Gold subscription and availability limits. The app does not request Yahoo credentials.
3. Import the CSV for the selected ticker. For example, RELIANCE.NS, RELIANCE.BO and EURUSD=X use separate browser keys. Recognizable filenames for a different ticker are rejected. A generic CSV cannot prove its instrument, source or frequency. Check the file yourself.
4. Open **Strategy Lab → Yahoo Finance**. Choose dates, fast and slow moving averages and a cost per side. Run the daily backtest. Inspect the net return, maximum close-to-close drawdown, comparison return, equity line and trades.

The import accepts 2 to 30,000 rows and files up to 3 MB within browser storage limits. It requires unique ISO dates before today in IST for cash or UTC for FX, validates positive OHLC ranges and sorts ascending. It uses Close as supplied, ignores Adj Close and volume, and skips no invalid rows. Gaps stay in the series. The next row is the next available trading observation. It does not verify holidays, splits or dividend adjustments. Replacing or deleting history affects only the selected ticker in this browser. Clearing site data removes these files and local planner drafts.

The test uses a single long-only moving average rule. Starting after the slow window, yesterday's fast average above the slow average means invested at the next available open. Otherwise the account is in cash. Entry and exit costs apply separately. Any final position closes at the last close. Buy and hold begins at the same first tradable open. The equity curve starts at 1. This is a fractional, unleveraged price-return simulation. It omits financing, spreads beyond the entered cost, dividends, taxes, lot constraints and market impact. Results are temporary. Daily bars never enter the minute engine, Kite stream, order routes or AI minute review.

## Priorities for backend work

| Priority | Change | Acceptance check |
|---|---|---|
| 1 | Confirm permitted Yahoo access and implement an explicit server-side history adapter. Validate the listing and currency before download. Limit requests, handle timeouts and throttling, and expose source errors. | A user selects ticker, interval and date range. A denied or partial response leaves all valid history intact and offers CSV import. |
| 1 | Store immutable datasets by venue, instrument, provider, interval, time zone, adjustment convention and revision. Track source hashes, missing sessions, duplicate conflicts and corporate actions. | An NSE import cannot replace BSE or Forex data. Repeating a run against a recorded dataset produces the same trades. |
| 1 | Add market-aware plans, journal records, signal links, reviews and deep links. Migrate old records conservatively. | Opening an exact decision restores its exchange, instrument and evidence cutoff without exposing later observations or another market's notes. |
| 2 | Share chart tools, indicators, saved layouts, alerts and keyboard controls across venues. Use actual exchange calendars, trading breaks and price increments. | The same chart actions work for FX, NSE and BSE. Switching symbols clears stale quotes, drawings and active review results. |
| 2 | Extend the evaluator to daily strategies, splits, cash sizing, currency conversion, fees, slippage, leverage policy, holdouts and reproducible reports. | Compare synthetic known-answer ledgers and a frozen licensed dataset for each venue. No look-ahead fills or unreported adjustments. |
| 2 | Make provider permissions and AI configuration visible before starting a task. Keep credentials and callback tokens out of browser storage, reports and logs. | Disconnected, denied, expired and offline states have a recovery path. Review works without a model when minute evidence is available. |
| 3 | Improve large catalogs, export, backup, accessibility and performance. Add keyboard and screen reader checks, restricted-storage tests, empty states and visual regression baselines. | All pages remain usable on a narrow screen and after service interruptions. Large imports avoid blocking navigation. |

## Scope and validation

This phase changes frontend pages, tests and documentation. The existing APIs, broker permissions and execution controls are unchanged. Isolated tests use generated CSV data and test storage. They exercise both exchanges, journal persistence, real minute import into the local test API, decision cutoffs, builder handoff, daily imports for both workspaces, ticker separation, mobile navigation and Kite callback behavior. Live accounts, Yahoo entitlements, licensed datasets and local model inference require separate verification.
