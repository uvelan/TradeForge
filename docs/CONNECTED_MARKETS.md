# Connected markets

See the [training data plan](research/TRAINING_DATA_PLAN.md) for Indian equities, Forex, gold, silver and MNQ futures, including the coverage checks still needed before replay.

**Research and paper trading only.** Kite is read-only. The server rejects real orders and offsite baskets even with legacy permission flags. The separate OANDA practice adapter is disabled unless explicitly configured. Keep a separate research profile. This guide describes capabilities, not proof of live provider coverage.

Choose **Forex** or **India** in the app header. Within Forex, open **Market Terminal → Connected markets** for practice feeds. Within India, select **NSE** or **BSE**. The preview has its own market selection and starts in India. Drag workspace tabs to reorder them. Compact mode, tab order, selected view and watchlists persist in the browser. The India workspace has Feed, Replay, Screener, Portfolio, Research, Broker and Settings. FX uses Feed, Replay, Research and Broker. F&O and real-money Forex execution are outside this release.

In **India → Data and practice**, open [Company history and corporate actions](COMPANY_HISTORY.md) to review dated research or try a simulated filing correction.

## Local setup

Use the repository's Python 3.13 and Node 24 setup. Reinstall from the updated requirements lock for the WebSocket client. For a new practice profile follow the [Linux startup instructions](../README.md). For an existing profile, shut down the app, back up both databases and use the launcher upgrade procedure. Additive research tables store immutable market data, timestamped evidence, transport switches, paper runs and order records. Restarting or restoring a local profile cannot reverse any broker-side instruction.

The local launcher disables MT5 requests. Explicit connected desk actions can contact Kite, Upstox, OANDA practice, RBI or the loopback model service. This is a single-user application. Run one local process. Never expose the terminal over a public tunnel. Use India Settings for Kite and Upstox or supply provider credentials through the server environment. Keep them out of source control and verification artifacts.

| Variable | Role |
|---|---|
| TRADEFORGE_KITE_API_KEY | Public app identifier |
| TRADEFORGE_KITE_ACCESS_TOKEN | Current externally obtained Kite access token |
| TRADEFORGE_KITE_USER_ID | Pinned user for interactive login and account monitoring |
| TRADEFORGE_KITE_API_SECRET | Optional server secret for exchanging a one-time request token |
| TRADEFORGE_UPSTOX_ACCESS_TOKEN | Optional server-managed Upstox token. Takes precedence over India Settings. |
| TRADEFORGE_OANDA_PRACTICE_ACCOUNT | Practice account ID |
| TRADEFORGE_OANDA_PRACTICE_TOKEN | Practice token |
| TRADEFORGE_OLLAMA_MODEL | Optional locally installed model name |
| TRADEFORGE_OPENAI_API_KEY | Optional server-side secret for GPT replay (exclusively; no fallback to OPENAI_API_KEY). |
| TRADEFORGE_OPENAI_MODEL | Optional GPT model supporting structured outputs on the Responses API. Defaults to gpt-4.1-mini. |
| TRADEFORGE_INDIA_OLLAMA_MODEL / TRADEFORGE_FX_OLLAMA_MODEL | Optional local model per replay agent. Each uses TRADEFORGE_OLLAMA_MODEL when its override is unset. |
| TRADEFORGE_INDIA_OPENAI_MODEL / TRADEFORGE_FX_OPENAI_MODEL | Optional GPT model per replay agent. Each inherits the general GPT model when unset. |

Select **India agent** or **Forex agent** under Agents to open that market’s replay. The market menu also offers **All markets** for a combined run. The two agents share the provider selected for a combined run and can use different models. Use separate runs to choose different providers. Model and fee settings are displayed in the replay. India-only snapshots ignore USD settings and Forex-only snapshots ignore INR settings.

For **Agents → Session replay**, start Ollama locally with an installed model or configure a backend key following the [OpenAI quickstart](https://developers.openai.com/api/docs/quickstart). Keep credentials out of the browser, chat and source control. Restart the backend after changing its environment. Use **Check connection** to refresh local availability or key configuration. OpenAI authentication is tested only on an explicit run.

**Run local model** calls Ollama on 127.0.0.1 port 11434. **Send to OpenAI and run** sends one normalized feature summary per eligible proposal, up to 20 paid calls per run. A run exceeding the limit stops without a completed result. Calls already made may be billed. The backend requests [structured output](https://developers.openai.com/api/docs/guides/structured-outputs) with storage disabled. Inference failures never substitute a rule verdict. The most recent successful result for matching replay inputs is stored locally in the market data folder under `model-replay`. The [replay study](research/INDIA_INTRADAY_REPLAY.md) explains eligibility and simulated execution.

## Connect Upstox from India Settings

1. In **India → Settings → Upstox**, open [Upstox Developer Apps](https://account.upstox.com/developer/apps). Sign in and select **Analytics**.
2. Reuse an active token if you have one. [Generating another token revokes the current one](https://upstox.com/developer/api-documentation/announcements/analytics-token/). If you need a token, select **Generate Token**, then **Confirm**. The [read-only Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/) lasts one year.
3. Select the **copy icon** beside the shortened token. This copies the full value.
4. Return to TradeForge, paste the token into **Upstox Analytics Token** and choose **Save Upstox token**. By default it stays in API memory until restart. **Remember on this Windows account** encrypts it with Windows DPAPI under the local app data folder in `TradeForge/Upstox`, scoped to this research database path. Other programs running as the same Windows user may be able to decrypt it.
5. Choose **Check Upstox connection** to request NSE and BSE RELIANCE quotes. Each exchange reports separately. A positive price and valid timestamp can come from the previous session. Results expire after five minutes. Saving alone does not verify access or change provider priority.

Stop any Upstox recording before replacing or removing the token. **Remove Upstox token** disconnects the local app and deletes its saved copy. Revoke access separately at Upstox. If the server manages the token, clear `TRADEFORGE_UPSTOX_ACCESS_TOKEN` and restart the API to enable local editing.

## Connect Kite from India Settings

1. Open **India → Settings** in the full app. Register the redirect URL shown there in your [Kite developer app](https://developers.kite.trade/apps). For the standard Windows start this is `http://127.0.0.1:4180/`. Use the same browser, hostname and port throughout sign-in. A paid [Connect subscription](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/what-are-the-charges-for-kite-apis) is required for live and historical market data.
2. Enter your Zerodha **client ID**, API key and API secret. Keep your password and second factor on Zerodha’s site. Select **Save credentials**. By default, the credentials last until the local API stops. **Remember on this Windows account** stores an encrypted copy in the Windows user’s local app data directory under `TradeForge/Kite`, scoped to this research database path. It uses [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) with user protection. Profile backups exclude this file. Other processes running as the same user may be able to decrypt it.
3. Choose **Sign in at Kite** and complete [Kite login](https://kite.trade/docs/connect/v3/user/). TradeForge returns to Settings, checks the client ID and exchanges a single-use request token. Start again if you cancel, change browsers, start a second login or take over five minutes. The access token stays in backend memory. Sign in after a restart or session expiry, normally at 06:00 IST.
4. Check both exchange rows. **Quote available** means Kite returned a positive RELIANCE price with a valid timestamp on that exchange. A quote can be from the previous session. This check does not prove streaming freshness. **Exchange disabled** means the Kite profile omits the exchange. **Data permission denied** means the quote request was refused. **No quote returned** means the sample was missing or invalid. Feed snapshots and recording starts are disabled while the exchange check reports disabled or denied. **Check connection** repeats the profile and quote checks. Results expire after five minutes. TradeForge makes no automatic background broker calls for this panel.
5. Select **NSE** or **BSE**, then **Feed → Save list → Get snapshot**. Inspect the quote times. **Record saved watchlist** starts the live stream. One recording can run at a time.

Stop an active Indian recording and the read-only broker monitor before switching credentials. **Disconnect** drops the local session. **Remove credentials** also erases the saved Windows copy. Neither revokes an external session at Zerodha. A changed login clears the previous broker view and quote snapshots when each tab refreshes its session status. If the server already has Kite environment variables, they take precedence and editing is disabled. A supplied access token can become active again after a restart. Remove those variables and restart the API to use the Settings form. The isolated preview has no credential controls.

The callback uses the frontend root and the local JSON API. The old manual token form has been retired. Only a login started from Settings can complete the browser exchange. The API rejects missing, reused, timed-out and mismatched login attempts. Keep callback URLs, credentials and HTTP traces private.

## Data and replay

- Save up to twelve instrument names. Use exact symbols in the selected venue. FX supports EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD.
- A recording lasts 1–480 minutes with one active recording per profile. The [Kite stream](https://kite.trade/docs/connect/v3/websocket/) uses full cash packets for unit-lot instruments. An interruption records an explicit gap and switches to sampled REST snapshots before reconnecting. JSONL preserves the transport timeline. [OANDA practice](https://developer.oanda.com/rest-live-v20/pricing-ep/) provides sampled pricing. Neither source guarantees a complete tick tape. Cross-broker substitution is disabled.
- Quotes preserve source time, receipt time, order, quality and fixed-point prices. Divisors are 100 for Indian cash, 1,000 for USDJPY and 100,000 for other supported FX. Interruption markers have a detection timestamp and no price. A late or stale price cannot execute a paper entry. A lost recording lease interrupts the session.
- Live charts use a rolling window of 4,096 observed records capped at 180 M1 bars. The edges can be partial. Top-of-book sizes are displayed when available. Indian volume is derived from changes in the cumulative count. Reconnects and partial windows can lose information. FX volume counts observations.
- Stop before downloading or saving an M1 snapshot. A saved sampled session records observation counts. It cannot supply equity trade volume for the portfolio lab. **Replay** also accepts completed provider candles, compatible saved MT5 or Dukascopy M1 partitions, and local CSVs up to 240 KB. The archive bridge honors feed metadata, UTC boundaries and receipts. Bars without a unique opening time or timely receipt are withheld.
- Use UTF-8 CSV with header `time,open,high,low,close,volume`. Provide a single day, ordered unique ISO minute opens with explicit UTC offsets, currency prices and integer volumes. The selected symbol identifies the file. Local input is self-declared.
- The standard Indian session is 09:15–15:30 IST on weekdays. The [2026 NSE closure schedule](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) and [selected dated amendments](ARCHIVE_COVERAGE.md#request-gaps) are included. Other notices, BSE closures and unsupported years need explicit Settings overrides. An override affects subsequent operations, never rewrites prior sessions, and cannot establish current tradability.
- **Portfolio → Fill history gaps** retrieves up to 90 instrument-days for the watchlist. It skips complete provider days, retains older pinned bars, and rejects conflicting overlapping data. Missing prices stay missing. Snapshot data never substitutes for recorded bid/ask arrivals.
- Use the slider, Space, arrow keys or playback controls. An amber line marks a gap. Automatic playback stops at a missing minute. Chart grouping is based on visible bars. The final interval may be forming. Relative strength and ATR use 14 bars. MACD shows the 12–26 EMA difference. The regime label uses 20-bar net movement divided by total absolute movement with a 0.4 threshold. It is descriptive.
- The profile groups volume by bar close. VWAP uses weighted typical prices. Select Anchor VWAP and click a candle to change its start. Draw with Level, Trend, Ray and Fibonacci tools. A two-point drawing needs a later endpoint. Drawings persist per session, symbol and timeframe. Save layout stores display preferences. A split-adjusted chart uses supplied share ratios through today, is separate from raw prices and disables paper decisions and review.
- Feed alerts are one-shot, server-side price thresholds on future receipts. Notification permission is optional. Desktop notifications require the feed view. Alert triggers can be reviewed after leaving the tab.

## Portfolio and forward paper trading

Single-session studies under Replay use one manual decision or the first opening-range qualification and the next contiguous open. The separate portfolio engine supports up to 500 complete stock-days per run from one cash exchange, one selected revision per stock and date. All amounts in the portfolio ledger are paise. Position sizes use whole shares without leverage. Slippage is configured in paise per share.

The opening range uses the first configured number of minutes. Trend compares a five-bar mean with the full preceding mean. The VWAP rule requires a reclaim of rolling weighted typical price. All signals check direction and volume. Custom conditions use an array of records with field, op and integer threshold. They combine with AND and cannot execute arbitrary code. The fields are return_bps, range_bps, volume_pct, distance_vwap_bps and efficiency_pct. Operators are lt, lte, gt and gte. Thresholds use basis points or whole percentages according to the field name.

Entries are sized from the next open before processing that minute's highs and lows. Simultaneous entries use alphabetical priority. The model reserves shared gross exposure and planned stop risk. A gap through the stop uses the open. An unresolved same-bar stop and target uses the stop. A full target takes precedence over an optional half reduction. Trailing improvements first affect a subsequent observation. The daily realized-loss guard blocks new entries and seeks to exit on subsequent prices. Gaps, friction and missing liquidity can exceed the modeled budget. The charge estimate follows the [Zerodha cash intraday schedule](https://zerodha.com/charges/) with separate brokerage, exchange fees, SEBI charges, GST, stamp duty and STT. Per-fill rounding, broker special charges, security group differences and historical rate changes can differ from a contract note.

Holdout dates start with independent capital. Discovery is limited to 100 stock-days. It compares three conditions and three window lengths using development net minus closed drawdown, requiring three closed development trades. Only the selected rules run on the held-out period. A small winning sample does not demonstrate a persistent edge. No survivorship correction is implied by the current stock list.

Forward paper accounts follow the symbols in a selected running Indian recording, starting at the next minute boundary. They require a new range of observations and a later eligible bid/ask after signal processing. Persisted recording cursors and conditional updates protect against repeated processing. Up to six accounts can operate concurrently. **Halt** stops entries and requests paper exits on subsequent observations. Unresolved positions at session termination suppress final net. Historical and forward periods can differ in sampling and instruments. Compare matching configurations and inspect the fill ledger.

## Screening, events and coaching

Use saved history without credentials or explicitly scan the Kite watchlist or eligible cash universe. The universe scan is batched and spans different observation times. Inspect the timestamps. It includes selected NSE index snapshots when available. Local change uses the preceding saved close and relative volume uses up to five earlier saved sessions. Sector averages are equal-weighted over available observations. A gap in saved days, incomplete current history, or a corporate action can distort rankings.

**Research** accepts a JSON object with an items array, up to 5,000 records. Each item needs venue, symbol, kind, published, title and a public HTTPS source. Publication times and optional occurs times use ISO 8601 with explicit offsets. Use * as the symbol only for market-wide news, flows or events. The values field is a numeric object. The desk records local ingestion time separately. Source links and supplied publication dates are assertions by the importer.

| Kind | Input |
|---|---|
| FINANCIAL | fcf, market_cap, ev, ebitda, debt and cash on the same currency scale. roic1, roic2 and roic3 are annual percentages. Add a sector string for peer medians. |
| DELIVERY | delivered and traded share quantities |
| FLOWS | fii_net and dii_net in consistent units |
| NEWS | Optional numeric values |
| EVENT | occurs gives the scheduled time |
| SPLIT | old and new are positive whole shares. occurs gives the effective time. |

The screener uses the latest dated financials available by its cutoff. It shows FCF yield, EV/EBITDA, the sector median excluding the selected company, three-year mean ROIC, net debt/EBITDA and delivery percentage. Unsupported ratios remain empty. The RBI action requests [public notices](https://rbi.org.in/Scripts/rss.aspx). Corporate data, flow records and calendar events require supplied evidence. Replay can measure the five completed minutes following an event against the prior five. The association cannot prove the cause of a move.

Decision review uses the visible price prefix and records published by the selected cutoff. Screenshots and user text can independently reveal later information. Local model review sends the plan, bounded evidence and optional image to [Ollama](https://docs.ollama.com/api/chat) on 127.0.0.1:11434. Choose an installed local vision model for PNG or JPEG input. TradeForge stores the screenshot digest, not the image. The model has no tools, broker authority or access to credentials. Review the answer critically. Daily review aggregates overlapping study scenarios separately from realized portfolio performance.

## Read-only account controls

Kite account snapshots check the pinned user when set. The monitor requires a pinned account. Start it from Broker to inspect the full order book, per-position pending stop quantities, conflicting orders, gross exposure and day P&L every 15 seconds plus request time. It continues while changing tabs and stops on process restart. A gap or failed request is displayed as stale or unavailable. Open the broker directly to manage any actual position. The monitor cannot protect an external account.

The optional maximums TRADEFORGE_KITE_MAX_INR, TRADEFORGE_KITE_GROSS_INR and TRADEFORGE_KITE_DAILY_LOSS_INR are positive whole rupees. A replacement estimate subtracts the selected unfilled reservation exactly once. The preview does not submit anything. An unresolved submission from an older version is reconciled using order identity and monotone fills. Missing and ambiguous matches stay unresolved. No resend occurs.

Kite manual dispatch and basket creation are unavailable. Old TRADEFORGE_KITE_DIRECT and TRADEFORGE_KITE_HANDOFF settings have no effect. A real protective order, cancellation or account exit must be managed at the broker. Emergency halt in Portfolio applies to all Indian paper accounts, cancels staged signals, blocks new accounts across restarts and requests exit on eligible subsequent quotes. Reset after exits settle. An account that runs out of observations stays unpriced.

The FX adapter targets OANDA practice only. Optional TRADEFORGE_OANDA_PRACTICE_ORDERS set to MANUAL requires positive TRADEFORGE_OANDA_MAX_UNITS and TRADEFORGE_OANDA_MAX_RISK_USD. Never supply production credentials.

## Data and practice

Open [Instrument and feed check](INSTRUMENT_CHECK.md) to review a dated set of up to four FX and Indian cash mappings. Try a synthetic quote, inspect listing and calendar evidence and see why a paper candidate might be blocked. This local check has no order authority.

For longer sessions use [Continuous observation](ROLLING_CAPTURE.md). This separate, opt-in worker shares a four-instrument limit across venues, resumes from stored cursors and rotates its storage while the interactive service runs.

Open this page in the normal Connected markets desk. The isolated preview keeps external calls and workers disabled. All provider keys are server environment variables. Unsupported permissions, subscriptions and unavailable archives remain visible. No provider account, tick archive, licensed dataset or local model is bundled.

| Source | Setup and coverage |
|---|---|
| [Upstox cash history](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) | [Upstox token](#connect-upstox-from-india-settings) plus an exact stock symbol and ISIN. Use completed dates from January 2022 onward. Fetches 27-day M1 batches, retains source revisions and reports missing days. The symbol is checked against the current [quote](https://upstox.com/developer/api-documentation/get-full-market-quote/). Historical identifiers without a current match need a dated import. |
| Upstox quotes | The alternate recorder samples full quotes at two-second intervals plus network time. Exchange timestamps, local receipts and available sizes remain separate. No claim of complete tick delivery. |
| [Twelve Data](https://twelvedata.com/docs/websocket/websocket-getting-started) | TRADEFORGE_TWELVE_DATA_KEY. Subscription coverage varies. A price without both bid and ask remains a reference observation. Quotes are rounded to the instrument grid. |
| Dukascopy | Select supported UTC hours over up to 366 days. Completed imports are reused. Transient failures are retried twice. Repeating the range resumes at missing hours. Bridge saved data through Replay. The archive has no original arrival times. |
| [Company statements](https://upstox.com/developer/api-documentation/announcements/company-fundamentals-api/) and [news](https://upstox.com/developer/api-documentation/get-news/) | Upstox token. Annual and quarterly income, annual cash flow, balance sheets, ratios, company news and corporate actions have separate availability. Ambiguous split ratios remain events. Review them before applying adjustments. |
| [Financial Modeling Prep](https://site.financialmodelingprep.com/developer/docs) | TRADEFORGE_FMP_KEY plus NSE entitlement. Fetch matched annual INR records and three consecutive fiscal years of ROIC. The historical EV, market cap and cash flow are fiscal observations. Review interest cover, margin change, short debt relative to cash and retrospective EPS surprises. No prediction or verified pre-release consensus is implied. |
| [Exchange timings](https://upstox.com/developer/api-documentation/get-market-timings/) | Sync a date for NSE and BSE. Explicit Settings overrides take priority, then synced hours, then the built-in calendar. A missing or multi-session day requires review. |
| [NSE](https://www.nseindia.com/) | Delivery imports use completed EQ daily reports. Institutional flows are provisional. Access can be unavailable. Use the evidence importer for corrections. |
| [NIFTY 500 membership](https://github.com/aditya-jha/nse-historical-membership) | Reconstructed intervals from the pinned catalog include historical names outside the current stock list where provided. Boundary dates require review. Unknown and delisted price histories are never invented. |

Optional Kite recovery checks missing dates in an Upstox request of at most 90 calendar days. Saved sessions remain provider-specific. Compare full digests using the two-ID cross-check. Review discrepancies in price, quantity and missing minutes. Claims of independent validation require genuinely independent upstream sources. A weekend without records stays marked as absent.

Saved recordings include minute-end bid/ask, exchange time, receipt time, sequence and available book sizes. Interrupted minutes and observations received after the minute boundary are excluded. Never promote sampled transactions into historical exchange volume. Older recordings remain readable.

## Cash strategy and evaluation

Open **India → Portfolio**. Choose the exchange and enter stocks for historical research or leave the field blank to use the watchlist. Select a base signal and direction. Save named immutable rule revisions. Opening an earlier revision and saving over a later one is rejected. A new name starts a separate history. The portfolio receipt stores the complete execution rules and stock-day IDs.

All extra conditions use completed, session-aligned minutes. BREAK requires a close outside the preceding range. SWEEP requires a one-sided excursion and a close inside. CRT uses the preceding candle as that range. FVG uses strict three-candle wick separation. BLOCK uses the most recent opposite body, displacement and first rejection of the displaced edge. SMT requires a same-time sweep and a comparison instrument that holds its boundary. This is a historical cash rule with no arrival attestation. It is unavailable for asynchronous forward feeds. These are explicit cash definitions, separate from the Forex evidence graph.

The default fee model remains an estimate. Import a JSON array of dated tariff objects to pin historical costs. Each object needs venue, start and end (inclusive ISO dates), reference (HTTPS), brokerage, cap, exchange, sebi, stamp, stt and gst. Supply rates in parts per ten million of turnover, cap in paise and GST as a whole percent. Each selected day must match exactly one schedule. Unsupported tariffs are never extrapolated. Top-of-book mode caps simulated forward quantities at the available opposite size. Unfilled entry units are cancelled. Pending exits continue on later observations. Snapshot size can recur. The model does not infer deeper liquidity or queue priority.

Rolling validation trains nine configurations on each prior window. At least three closed training trades qualify a candidate. It ranks by net minus drawdown and evaluates the selected rule on the next disjoint window with fresh starting capital. Unselected folds and final incomplete periods are listed. The 1,000-path default resamples held-out daily net in paise at fixed exposure. The default breach threshold is 30 percent of starting capital. This stress statistic is not a forecast. Drift compares matching rules and symbol sets against earlier holdouts. Repeated dates do not enter pooled results. Fewer than 30 trades on either side stays a small sample.

## Review clocks and coaching

Strict views use records both published and received at or before the cutoff. Publication-only event display is explicitly retrospective. Decision review always uses strict evidence. The journal similarity search uses recorded studies available before the decision, the same feed and price basis, and earlier dates. It ranks by absolute differences in 20-minute return, range and relative volume. The topic checklist checks mentions only. Optional image extraction checks the last visible label, timestamp, OHLC and applicable volume against the selected candle. An image cannot certify its own timing or the rest of a chart.

The opt-in schedule runs on the local server. Weekday premarket research runs between 08:45 and 09:15 IST. Review runs from 18:00 IST until midnight. The worker saves a daily and trailing seven-day review with journal links, repeated practice flags and sample counts. Local Ollama input for scheduled review includes short notes only when enabled. The current screen configures one issuer per exchange. Updating replaces that schedule. A stopped server misses its window. The web preview has no schedule. External refreshes and local model calls are off by default.

## Verification and rollback

Branch pushes run Linux regression, public-data packaging, Windows verification and hosted load checks. Tests do not use accounts, trading permissions or private archives. Inspect the workflow for the exact commit. Public archive availability can be partial even on a successful run.

Stop the application before upgrading, preserve both databases and the profile, and restore a pre-upgrade backup in a separate directory if needed. Earlier versions may contain live order code. Remove all execution and broker settings before any rollback.
