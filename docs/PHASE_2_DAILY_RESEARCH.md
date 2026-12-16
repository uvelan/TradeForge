# Phase 2 · Daily research for Forex, NSE and BSE

## Forex Market Terminal

In **Forex → Market Terminal → Terminal (Chart & Orders)**, open **Market data source**.

- **MT5** keeps the broker instrument and timeframe selected. If the first live request fails, the stream reports a broker error or polling cannot fetch candles, the chart shows the matching Yahoo history when available. TradeForge retries MT5 after 5, 10, 20 and then 30 seconds between attempts while this chart tab is active. **Retry MT5 now** starts an immediate attempt. Recovery reloads a full live chart before restarting its stream.
- **Yahoo Finance** keeps the chart in historical mode until another source is selected. The choice persists on reload. Choose a supported currency pair and Daily, Weekly or Monthly. Aggregated candles use daily data, with potentially partial periods at either end. **Evidence** shows the date range, source and available quality information. **Refresh Yahoo** requests a new daily snapshot.
- Yahoo prices are labelled **Historical · Not live**. They do not populate MT5 quote, broker, order book or replay inputs. The fallback never substitutes a different pair for an unsupported instrument. The seven supported pairs are listed below. Offline preview and saved broker replay remain separate.

The terminal reads the latest matching Yahoo Close dataset from local storage first. If the latest weekday is missing, it requests the standard two-year range through yesterday UTC. A failed refresh leaves available history visible with its last date. If the TradeForge backend itself is unreachable, only an existing browser CSV can be shown until service resumes.

## Start a backtest

1. Open **Strategy Lab → Yahoo Finance**. Select the pair, or switch to India and select the exchange and stock. Use the Feed watchlist to add a stock.
2. Choose the start and end dates and the price basis. **Download and backtest** uses the [configured provider order](market-data-priority.md) and saves a report. Choose **Yahoo Finance only** for a pinned Yahoo request. **Refresh history** explicitly checks for a new revision.
3. For a saved dataset, use **Test saved revision**. The saved range can differ from the dates in the download form. **Use saved dates and basis** copies them into the form.
4. Expand **Daily strategy and costs** to edit the rule, period lengths, costs, account, lot increment and optional holdout. Save a named version before testing to retain its rule ID. Choose a saved report to reopen the recorded result. Export the report and source JSON together for reproducibility.
5. Use **Freeze signal at close** to preserve a date, price evidence and rule. Save a long, short-scenario or pass decision. Check the saved decision, record a paper outcome, or open an exact revision. Keep revisions separate when correcting the plan. The simulation itself is long only.

## Data and failure behavior

The application uses [yfinance](https://pypi.org/project/yfinance/) for personal research. Yahoo data availability and use rights vary. TradeForge does not sign into Yahoo, send broker credentials or substitute a different listing. The daily workspace uses completed sessions. Minute replay has a separate provider selection path. CSV fallback remains available as an independent browser-only simulation. Yahoo daily prices do not enter the intraday replay, broker, signal execution or order paths.

Forex covers EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD. Stock symbols use the selected exchange. The adapter verifies ticker, listing, type and currency before saving. A failed request leaves all existing snapshots available. An exact refresh cannot drop previously saved dates. Large gaps, unreadable OHLC, incomplete bars, mismatched instruments and duplicate dates reject the request. Shorten the requested period if a listing has limited coverage. Yahoo can omit the latest BSE close. The BSE picker starts two days behind today for this reason.

Dates are inclusive session labels. The adapter passes an exclusive end to yfinance. It accepts days before today in IST for cash and UTC for Forex. Calendars use local overrides where available, then the existing NSE calendar for covered years. Other weekday gaps may be holidays. Values stay missing. The daily report uses the next available open. If the Yahoo FX open or close extends beyond its reported range by at most 0.1% of close, the high/low envelope expands to contain it and the original range is retained in the export. Larger differences fail validation.

Yahoo Close uses the provider's reported OHLC. Adjusted OHLC scales every price by the adjusted-close ratio. The dataset retains adjustment factors, volumes, dividends and splits. Adjusted prices can incorporate later corporate actions. A historical signal on a dataset acquired later cannot prove what the market knew at the time. There is no separate dividend credit or automatic tax calculation.

## Simulation and reporting

- SMA holds while the fast moving average exceeds the slow average. Channel breakout enters above the previous slow-window high and exits below the previous fast-window low.
- All ordinary fills use the next available open after a completed signal. An open position is liquidated at the final close. The comparison uses the same warm-up, cost model, lot constraints and allocation.
- The model uses cash-limited whole units, no leverage, configurable spread, slippage, per-side fee, minimum fee, extra sell cost and optional annual financing over calendar days. Set appropriate costs for the instrument. The daily defaults are illustrative. The separate minute-based cash portfolio retains its own charge model.
- Cash accounts use INR. Forex uses quote currency by default. For USD-base pairs the optional USD account settles price differences at the applicable conversion rate. Decision sizing and self-reported outcomes use quote currency. Overview groups outcomes by currency.
- Equity and drawdown use daily closes. The report includes the fill ledger, trade count, skipped size-constrained entries, costs and benchmark. Each holdout or fixed window starts flat with earlier data available for indicator warm-up.
- Optional walk-forward training chooses among half, original and double fast periods using only the preceding training window, then evaluates the selection on the following test window. Reported windows are independent. The main equity curve remains the fixed-rule run.
- Overview and Signal Explorer show saved daily breadth by date for up to 25 listings per page. Counts include only the displayed date. The fixed SMA 10/30 states describe research rules. They do not represent live quotes or investment recommendations.

## Persistence and controls

Local endpoints are under `/research/api/markets/daily`. Existing loopback, trusted-origin and offline-preview controls apply. The SQLite tables are installed during startup. Immutable revisions have content digests, parent references, exchange, symbol and creation time. Notes, decisions and outcomes link to the existing journal. Legacy India notes are included using their original anchored title convention. The user can still retain unsaved drafts in browser storage.

| Endpoint | Purpose |
|---|---|
| GET status, catalog, forex/latest, item/{id} | Provider configuration, storage, paged records and exact revision lookup |
| POST history, rules, run | Download or reuse history, save a rule version and run a simulation |
| GET chart, POST layout | Saved daily, weekly and monthly charts, averages, horizontal levels and historical crossing alerts |
| POST signals, plans, review | Freeze evidence, save a decision revision and review through the cutoff |
| POST notes, outcomes | Journal a lesson and record one self-reported outcome per plan revision |
| GET overview, journal | Compare dated breadth and filter the journal by venue and instrument |

Deterministic review works without a model. Optional local coaching uses the existing Ollama integration and its curated output checks. Settings reports configuration, not model availability. A model must be configured and reachable for inference. No live execution permissions changed.

## Boundaries and remaining work

Daily tests support the two daily rule families above. Arbitrary intraday Forex and cash strategy definitions still use their respective engines. The daily chart supports saved horizontal levels and crossing checks on loaded data. It does not replicate every Forex drawing, synchronized chart layout or live push alert. Exchange-specific fees, regional tax changes, complete historical exchange calendars and point-in-time membership require verified external inputs. No data source can supply an absent listing history automatically. Current provider metadata must pass the identity checks.

## Verification

Run the focused backend suite with `python -m pytest research_backend/tests/test_daily_workspace.py`. The regular suite uses offline fixtures. From the frontend directory run `npm run build`, `npm test` and `npm run e2e -- daily-research.spec.ts india-pages.spec.ts` with isolated test ports and the project interpreter. Set `TRADEFORGE_LIVE_YAHOO=1` only to run the public-network tests for EURUSD, RELIANCE.NS and TCS.BO. Test data and decisions are isolated from local app storage.
