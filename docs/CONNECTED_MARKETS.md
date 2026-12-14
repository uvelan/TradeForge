# Connected markets

**Implementation pending verification.** Use an isolated practice profile. Leave broker permissions unset. Live order operations can affect a real account. No broker connection, dispatch, model invocation, runtime test or load run is part of this implementation handoff.

Open **Market Terminal → Connected markets**. Choose India NSE, India BSE or Forex Practice. Drag workspace tabs to reorder them. Compact mode, tab order, selected view and watchlists persist in the browser. The India workspace has Feed, Replay, Screener, Portfolio, Research, Broker and Settings. FX uses Feed, Replay, Research and Broker. F&O and real-money Forex execution are outside this release.

## Local setup

Use the repository's Python 3.13 and Node 24 setup. Reinstall from the updated requirements lock for the WebSocket client. For a new practice profile follow the [Linux startup instructions](../README.md). For an existing profile, shut down the app, back up both databases and use the launcher upgrade procedure. Additive research tables store immutable market data, timestamped evidence, transport switches, paper runs and order records. Restarting or restoring a local profile cannot reverse any broker-side instruction.

The local launcher disables MT5 requests. Explicit connected desk actions can contact Kite, OANDA practice, RBI or the loopback model service. This is a single-user application. Run one local process. Never expose the terminal over a public tunnel. Supply credentials in the process environment only. Keep them out of source control and verification artifacts.

| Variable | Role |
|---|---|
| TRADEFORGE_KITE_API_KEY | Public app identifier |
| TRADEFORGE_KITE_ACCESS_TOKEN | Current externally obtained Kite access token |
| TRADEFORGE_KITE_USER_ID | Pinned user for interactive login and order permissions |
| TRADEFORGE_KITE_API_SECRET | Optional server secret for exchanging a one-time request token |
| TRADEFORGE_OANDA_PRACTICE_ACCOUNT | Practice account ID |
| TRADEFORGE_OANDA_PRACTICE_TOKEN | Practice token |
| TRADEFORGE_OLLAMA_MODEL | Optional locally installed model name |

With a key, secret and user pin configured, use **Settings → Sign in at Kite**. Complete [Kite authentication](https://kite.trade/docs/connect/v3/user/) and provide the one-time request token from your registered redirect to the local form. The resulting access token stays in server memory. Restarting removes that override. Sign in again after expiry. No automated password or second-factor handling is provided. [Market data access](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/what-are-the-charges-for-kite-apis) depends on account entitlement.

## Data and replay

- Save up to twelve instrument names. Use exact symbols in the selected venue. FX supports EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD.
- A recording lasts 1–480 minutes with one active recording per profile. The [Kite stream](https://kite.trade/docs/connect/v3/websocket/) uses full cash packets for unit-lot instruments. An interruption records an explicit gap and switches to sampled REST snapshots before reconnecting. JSONL preserves the transport timeline. [OANDA practice](https://developer.oanda.com/rest-live-v20/pricing-ep/) provides sampled pricing. Neither source guarantees a complete tick tape. Cross-broker substitution is disabled.
- Quotes preserve source time, receipt time, order, quality and fixed-point prices. Divisors are 100 for Indian cash, 1,000 for USDJPY and 100,000 for other supported FX. Interruption markers have a detection timestamp and no price. A late or stale price cannot execute a paper entry. A lost recording lease interrupts the session.
- Live charts use a rolling window of 4,096 observed records capped at 180 M1 bars. The edges can be partial. Top-of-book sizes are displayed when available. Indian volume is derived from changes in the cumulative count. Reconnects and partial windows can lose information. FX volume counts observations.
- Stop before downloading or saving an M1 snapshot. A saved sampled session records observation counts. It cannot supply equity trade volume for the portfolio lab. **Replay** also accepts completed provider candles, compatible saved MT5 or Dukascopy M1 partitions, and local CSVs up to 240 KB. The archive bridge honors feed metadata, UTC boundaries and receipts. Bars without a unique opening time or timely receipt are withheld.
- Use UTF-8 CSV with header `time,open,high,low,close,volume`. Provide a single day, ordered unique ISO minute opens with explicit UTC offsets, currency prices and integer volumes. The selected symbol identifies the file. Local input is self-declared.
- The standard Indian session is 09:15–15:30 IST on weekdays. The original [2026 NSE closure schedule](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) is included. Later notices, special sessions, BSE closures and other years need explicit Settings overrides. The exchange notice takes precedence. An override affects subsequent operations, never rewrites prior sessions, and cannot establish current tradability.
- **Portfolio → Fill history gaps** retrieves up to 90 instrument-days for the watchlist. It skips complete provider days, retains older pinned bars, and rejects conflicting overlapping data. Missing prices stay missing. Snapshot data never substitutes for recorded bid/ask arrivals.
- Use the slider, Space, arrow keys or playback controls. An amber line marks a gap. Automatic playback stops at a missing minute. Chart grouping is based on visible bars. The final interval may be forming. Relative strength and ATR use 14 bars. MACD shows the 12–26 EMA difference. The regime label uses 20-bar net movement divided by total absolute movement with a 0.4 threshold. It is descriptive.
- The profile groups volume by bar close. VWAP uses weighted typical prices. Select Anchor VWAP and click a candle to change its start. Draw with Level, Trend, Ray and Fibonacci tools. A two-point drawing needs a later endpoint. Drawings persist per session, symbol and timeframe. Save layout stores display preferences. A split-adjusted chart uses supplied share ratios through today, is separate from raw prices and disables paper decisions and review.
- Feed alerts are one-shot, server-side price thresholds on future receipts. Notification permission is optional. Desktop notifications require the feed view. Alert triggers can be reviewed after leaving the tab.

## Portfolio and forward paper trading

Single-session studies under Replay use one manual decision or the first opening-range qualification and the next contiguous open. The separate portfolio engine supports up to 500 complete stock-days per run from one cash exchange, one selected revision per stock and date. All amounts in the portfolio ledger are paise. Position sizes use whole shares without leverage. Slippage is configured in paise per share.

The opening range uses the first configured number of minutes. Trend compares a five-bar mean with the full preceding mean. The VWAP rule requires a reclaim of rolling weighted typical price. All signals check direction and volume. Custom conditions use an array of records with field, op and integer threshold. They combine with AND and cannot execute arbitrary code. The fields are return_bps, range_bps, volume_pct, distance_vwap_bps and efficiency_pct. Operators are lt, lte, gt and gte. Thresholds use basis points or whole percentages according to the field name.

Entries are sized from the next open before processing that minute's highs and lows. Simultaneous entries use alphabetical priority. The model reserves shared gross exposure and planned stop risk. A gap through the stop uses the open. An unresolved same-bar stop and target uses the stop. A full target takes precedence over an optional half reduction. Trailing improvements first affect a subsequent observation. The daily realized-loss guard blocks new entries and seeks to exit on subsequent prices. Gaps, friction and missing liquidity can exceed the modeled budget. The charge estimate follows the [Zerodha cash intraday schedule](https://zerodha.com/charges/) with separate brokerage, exchange fees, SEBI charges, GST, stamp duty and STT. Per-fill rounding, broker special charges, security group differences and historical rate changes can differ from a contract note.

Holdout dates start with independent capital. Discovery is limited to 100 stock-days. It compares three conditions and three window lengths using development net minus closed drawdown, requiring three closed development trades. Only the selected rules run on the held-out period. A small winning sample does not demonstrate a persistent edge. No survivorship correction is implied by the current stock list.

Live paper accounts follow the symbols in a selected running Indian recording, starting at the next minute boundary. They require a new range of observations and a later eligible bid/ask after signal processing. Persisted recording cursors and conditional updates protect against repeated processing. Up to six accounts can operate concurrently. **Halt** stops entries and requests paper exits on subsequent observations. Unresolved positions at session termination suppress final net. Historical and forward periods can differ in sampling and instruments. Compare matching configurations and inspect the fill ledger.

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

## Broker boundaries

**Keep these options unset on the unverified branch.** Market data and paper workflows work without execution permissions. Changing a permission requires a server restart.

| Variable | Meaning |
|---|---|
| TRADEFORGE_KITE_MAX_INR | Whole-rupee per-entry notional cap |
| TRADEFORGE_KITE_GROSS_INR | Whole-rupee gross exposure cap including working orders |
| TRADEFORGE_KITE_DAILY_LOSS_INR | Whole-rupee loss threshold for the broker day snapshot |
| TRADEFORGE_KITE_HANDOFF | REVIEW_ONLY permits an optional [Kite offsite basket](https://kite.trade/docs/connect/v3/basket/). The user submits in Kite. |
| TRADEFORGE_KITE_DIRECT | MANUAL permits operator-confirmed real order requests and disables basket preparation. |
| TRADEFORGE_OANDA_PRACTICE_ORDERS | MANUAL permits demonstration orders on flat USD practice accounts. |
| TRADEFORGE_OANDA_MAX_UNITS and TRADEFORGE_OANDA_MAX_RISK_USD | Positive whole practice limits |

Both Indian paths require a pinned user and all three limits. Direct [Kite order management](https://kite.trade/docs/connect/v3/orders/) supports regular MIS limits, repricing, cancellation, partial reduction, a separate stop-limit request, tightening an unfilled stop and a full exit request for the selected position. A manual preview expires after 30 seconds. Review account, side, quantity, symbol, trigger and limit before typing the displayed phrase. No background strategy or AI route sends orders. There is no automatic real-money protection, broker-wide flatten or guarantee of a fill. Stops can remain unfilled. Active orders can conflict with exits. Use the broker directly for urgent action.

The broker snapshot and exposure checks run on demand and when preparing or confirming a request. A loss breach or operator lock blocks new risk within TradeForge. It cannot control activity in another application, revoke a basket already sent or cancel outstanding orders. A day-loss lock cannot be reset that day. Unlock requires a flat account with no unresolved requests. Unknown dispatches are never automatically resent. Review broker status directly and use **Refresh and reconcile**. A missing or ambiguous acknowledgement can require manual investigation. Do not delete local state to work around a block.

The FX order path remains OANDA practice only. EURUSD and GBPUSD are eligible with a worst price, stop and target on supported flat USD practice accounts. Use the provider for live position management.

## Delivery and rollback

No new test cases accompany this batch. Heavy load runs stay in the manual GitHub Actions workflow. The earlier branch's green verification does not cover this code. No real-order operation should be enabled on the strength of a source review. Keep existing private source pins intact.

For rollback, stop recording, check any actual orders and positions with the broker and stop the server. Preserve the current profile separately. Restore the earlier code and a pre-upgrade backup in a separate empty directory. Restoring files does not reverse market activity.
