# Connected markets

This is an unverified implementation branch. Keep broker dispatch and real order handoff disabled until each workflow has been reviewed. No credential, account, or subscription is bundled.

Open **Market Terminal → Connected markets**. Choose **India · NSE** or **Forex · Practice**. The profile shares the research database and learning journal with the rest of TradeForge. Market prices, recordings, paper studies and broker receipts use separate tables. This preserves the existing MT5 archive and USD portfolio contracts. The connected desk does not submit trades from a chart, a saved strategy, an alert, a schedule or a paper account.

## First use without credentials

Use the launcher's normal loopback address at port 4180. Use a separate practice profile. If upgrading an existing profile, stop both services and use the launcher's backup and upgrade procedure first. The terminal disables MT5. The new desk contacts external providers only in response to an explicit provider operation or while a requested recording is running.

1. Save up to twelve comma-separated symbols. Choose the instrument in the watchlist. Lists persist in this browser. Watchlist examples are editable and imply no recommendation.
2. Choose a day and a local UTF-8 CSV. The header must be `time,open,high,low,close,volume`. Each row must be a completed M1 candle with a unique ascending ISO 8601 open timestamp including its offset. Use one symbol per file. The file has no symbol field, so the selected instrument and date must match its source. Maximum size is 240 KB in the interface. Use prices in currency units and integer volume. A local file is self-declared data.
3. NSE cash uses IST and standard weekdays from 09:15 up to 15:30 exclusive. Special sessions are outside this version. The desk does not infer exchange holidays from a weekday. Provider availability and market status must be checked separately. FX uses a UTC day. Missing minutes include closures and are never filled. An active minute is excluded.
4. Replay starts at the first bar. Use **Next**, **Back**, the slider or automatic playback. A missing minute pauses playback. The chart draws the last 80 visible bars. Approximate session VWAP uses typical price weighted by reported shares for NSE trade bars. It is based on observed bars only.
5. Use **Paper trade and strategy review** to record a decision. Enter capital in the quote currency, risk and stop distance in basis points, a reward multiple scaled by 10,000, a maximum whole-unit quantity, estimated variable costs in basis points and fixed charges per fill in the instrument's smallest price units. Enter a separate adverse price shift per fill for assumed friction. Estimated charges do not constitute an exchange or broker fee schedule.
6. Manual studies enter at the next available contiguous M1 open after the selected decision candle. The opening-range mode examines the full NSE trade session. It takes the first qualifying close after the 15-minute range, beyond the relevant range boundary and on the correct side of prior volume-weighted typical price. Volume must be at least 1.5 times the preceding mean minute volume. Missing bars before confirmation block the scan. It does not use a future session or future volume.
7. Position size is bounded by capital without leverage, planned stop loss including estimated costs and the quantity cap. An opening gap through a stop uses the adverse open. If both levels are reached inside one bar with no decisive open, the stop wins. Any remaining position requires the final session close. Missing exit evidence leaves net unavailable. Real stops can slip beyond the planned loss. Closing at the final bar is a model, independent of a broker's intraday square-off cutoff.
8. Each study saves its terms, source digest, result and a learning journal entry. Repeating identical terms and reasoning on the same input returns the original evidence. Open a saved session to revisit outcomes and jump to the decision bar. The journal Markdown file is derived from the database.

## Provider connections

Set credentials only in the environment of the local server process. Never place tokens in frontend configuration, a committed environment file, screenshots, reports or Actions secrets for the load workflow. Replace expired credentials outside the app and restart the server. Use trusted local accounts only. This is a loopback single-user application.

| Server variable | Purpose |
|---|---|
| `TRADEFORGE_KITE_API_KEY` | Kite app key. A prepared handoff passes this public identifier to Kite. |
| `TRADEFORGE_KITE_ACCESS_TOKEN` | Current Kite access token for the authorized user. |
| `TRADEFORGE_OANDA_PRACTICE_ACCOUNT` | OANDA practice account identifier. |
| `TRADEFORGE_OANDA_PRACTICE_TOKEN` | Practice API token. There is no live OANDA host in this desk. |

Kite market data requires an eligible subscription. [Zerodha's subscription guide](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/what-are-the-charges-for-kite-apis) describes the distinction between order access and historical or live data. Use [Kite authentication](https://kite.trade/docs/connect/v3/user/) outside TradeForge. The adapter uses the [instrument list and quote endpoint](https://kite.trade/docs/connect/v3/market-quotes/) and [minute history](https://kite.trade/docs/connect/v3/historical/). It resolves the current exchange symbol before retrieval. It does not reconstruct historical instrument changes or corporate actions. For renamed or delisted instruments use a separately reviewed file.

**Get snapshot** makes one provider request for the saved symbols. **Record saved watchlist** starts a server-side recording lasting 1–480 minutes. One active session is allowed per profile. NSE samples the top of the book, last price and cumulative volume approximately every two seconds plus response time. A simultaneous manual refresh can encounter the shared quote rate limit. FX uses the [OANDA practice pricing stream](https://developer.oanda.com/rest-live-v20/pricing-ep/) for EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD. Both feeds are sampled. Neither guarantees every tick.

The recorder continues when switching tabs. Each observation has a sequence, provider and receipt clocks, fixed-point prices and a quality flag. Use a divisor of 100 for NSE, 1,000 for USDJPY and 100,000 for the remaining FX pairs. Unavailable and interruption rows have no market price and use the local detection time. Outages use bounded reconnects. A lost recorder lease becomes interrupted. No automatic trade or recording restart occurs. Reopen after restart to inspect the state.

Stop before exporting JSONL or choosing **Use stopped recording**. Pick a matching market, symbol and day. Only complete elapsed minutes with usable observations are used. NSE sampled last prices and FX sampled bids retain their own basis. Their counts are observations, never exchange volume. Their CSV export labels that field `observations` to prevent an accidental trade-volume import. Provider FX history uses midpoint candles.

## Broker controls

Leave the following settings unset while implementing and reviewing. Market data and local paper features work independently of order permissions.

| Permission | Additional server settings |
|---|---|
| Manual Kite handoff | `TRADEFORGE_KITE_HANDOFF` must be `REVIEW_ONLY`. `TRADEFORGE_KITE_MAX_INR` sets a positive whole-rupee per-ticket notional cap. |
| Manual OANDA practice orders | `TRADEFORGE_OANDA_PRACTICE_ORDERS` must be `MANUAL`. `TRADEFORGE_OANDA_MAX_UNITS` and `TRADEFORGE_OANDA_MAX_RISK_USD` must be positive whole numbers. |

A preview expires after 30 seconds. The operator must type the exact confirmation phrase. The server rechecks the quote and limits before consuming a single-use ticket. It rejects missing books, future times, quotes over five seconds old, spreads above 25 basis points and limit or bound prices more than 50 basis points from the relevant side. These are application constraints. They do not establish suitability or eligibility.

**Kite** prepares one read-only NSE MIS DAY limit ticket during the desk's 09:15–15:15 IST weekday window. A separate browser action sends it to [Kite's offsite basket](https://kite.trade/docs/connect/v3/basket/). Final approval is on Kite. Check the logged-in account, order status, protections, margin, tradability and exit arrangements in Kite. There is no automatic protection or liquidation in this path. A handoff is neither a broker acknowledgement nor a fill. Use the same account and current token to match the unique tag and order terms against [the day's order book](https://kite.trade/docs/connect/v3/orders/). A changed Kite token separates the local ticket view. If in doubt, use Kite directly.

**OANDA practice** supports EURUSD and GBPUSD on flat, non-MT4 USD practice accounts with no pending orders. A [fill-or-kill market order](https://developer.oanda.com/rest-live-v20/order-ep/) includes a worst price, attached stop and target. An ambiguous response stays unresolved and blocks additional practice dispatches for that account. The history view checks the client order ID. There is no automatic resubmission. If no definitive matching response is available, leave dispatch disabled and investigate with the provider. Use the broker to close, cancel or modify positions and verify protective orders. Removing permission and restarting the application cannot cancel a previously submitted order.

## Verification and rollback

This branch adds no test cases. Heavy verification is deferred. The manual **TradeForge manual market load** workflow reuses the existing dense recovery, synthetic forward soak and two-process recording checks on isolated Linux storage. Once the workflow is on the default branch, GitHub Actions can dispatch it for a selected revision. It records the commit, logs, elapsed time and memory evidence. It exercises existing fixtures and does not certify new provider integrations. No credentials or private archives belong in those jobs.

The T10, paired and original Midnight private histories remain subject to their existing source pins. Public data and CSVs cannot verify those pins.

To roll back, stop captures, resolve outstanding broker activity in the broker interface and stop TradeForge. Preserve the current profile separately. Return to the previous revision and restore the pre-upgrade profile into an empty destination. A profile restore does not undo broker-side actions.
