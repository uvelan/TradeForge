# Market data priority

In **Settings → Market data priority**, move providers into the order you want, set a midpoint alert threshold and choose **Save priority**. This browser keeps separate choices for Forex, NSE and BSE. Restore defaults resets the form. Save to apply it.

| Use | Default order |
|---|---|
| Live Forex quotes | MT5 → Swissquote AT standard |
| Forex daily research, automatic breakout and minute replay | MT5 → Dukascopy → Yahoo Finance |
| Extended FX history and daily chart during MT5 outages | Dukascopy → Yahoo Finance |
| Indian quotes | Kite → Upstox → Yahoo Finance (last price only) |
| NSE and BSE daily research and minute history | Kite → Yahoo Finance |
| Adjusted daily prices | Yahoo Finance only |

## Live monitoring

The monitor checks both providers for the selected instrument when its page is visible. It polls about five seconds after each response, backing off to 15 seconds when both are unavailable. It returns to the preferred fresh feed automatically. In India → Settings, connect Kite or [set up Upstox](CONNECTED_MARKETS.md#connect-upstox-from-india-settings). The server can also supply TRADEFORGE_UPSTOX_ACCESS_TOKEN. Upstox searches for the exact cash listing and checks the venue, symbol and ISIN. Renew expired logins with the provider.

Quotes require a positive, uncrossed bid and ask. Observations older than ten seconds or more than five seconds ahead are excluded. The monitor compares midpoints when the two feed timestamps differ by at most five seconds. Default alerts start above one pip in Forex or five basis points relative to the selected midpoint in India. A pip is 0.01 for USDJPY and 0.0001 for the other six supported FX pairs. A quiet or closed market can show no fresh quote.

The midpoint plot holds at most 120 samples and resets when the feed changes or coverage breaks. Swissquote supplies a reference quote plot. It cannot replace the original MT5 order book, indicator history or execution evidence. Native charts, saved snapshots, watchlist recordings and broker operations remain tied to their chosen source. No fallback authorizes trades.

## Yahoo Finance fallback in India

Open **India → Market Terminal**, choose NSE or BSE, then select a watchlist symbol. If neither broker has a fresh, valid two-sided quote, the monitor requests that exact equity from Yahoo Finance. The fallback is enabled by default. Turn it off separately for either exchange in **Settings → Market data priority**. The broker order and midpoint alert threshold remain independent of this option.

The reference panel shows the exchange ticker, last reported price, its IST timestamp and age, and completed minute closes. It leaves gaps in the chart, excludes off-session bars and counts only missing trading minutes between bars. Scheduled breaks are excluded from the count. The last reported price can arrive later than the final minute bar. [Yahoo’s exchange guide](https://help.yahoo.com/kb/finance/article-exchanges-data-delays-sln2310.html) lists NSE as real-time and BSE as delayed by 15 minutes. Actual delivery can be slower.

| Badge | Meaning during the regular cash session |
|---|---|
| LIVE | NSE price younger than 30 seconds |
| DELAYED | NSE price between 30 and 90 seconds old, or BSE price younger than 16 minutes 30 seconds |
| STALE | Older price, a previous session or a failed refresh during trading |
| MARKET CLOSED | Outside the configured session, including scheduled breaks and known holidays |

The monitor uses the local exchange calendar, including overrides. Where holiday data is unavailable it assumes a weekday session from 09:15 to 15:30 IST. Last prices outside the session remain historical references. Each server shares a 20-second quote cache across tabs and pauses Yahoo quote downloads for two minutes on provider rate limits. Local download contention does not start that cooldown. On a timeout the panel can retain the last verified price with its original timestamp and a warning. Saving the fallback preference updates open tabs for the same exchange. Broker checks continue and automatically reclaim the display when a fresh book returns.

The monitor API keeps Yahoo data in a separate `reference` field. A Yahoo price never supplies a broker selection, bid, ask, midpoint, depth, discrepancy alert, recording or paper fill. The watchlist snapshot and recording controls still require a broker. Daily and minute history use the separate policies below.

## Backtests and coverage

- Choose **Automatic** in Daily research. **Extended history** skips MT5. Explicit Yahoo requests keep their own revisions. Downloads try the next provider if a source is unavailable, malformed or fails coverage checks. Refreshes cannot remove dates from an existing revision. The report links to the chosen source. Daily gaps can include unverified holidays. No prices are filled.
- FX daily prices follow provider session dates. MT5 uses a verified broker clock and bid bars. Dukascopy uses UTC bid bars. Yahoo supplies its own OHLC. Different session boundaries can change results. Kite prices carry no separate corporate action ledger.
- In Forex Strategy Lab, **AUTO** tests completed UTC weekdays. It requests one day for minute intervals, the last two consecutive weekdays for H1 and the last complete Monday–Friday window for H4. MT5 and Yahoo supply native hourly bars for H1 and H4. It takes the longest continuous stretch of up to 700 complete bars from one provider, trying alternatives for incomplete coverage. A run needs 25 bars. D1 uses two years of completed daily sessions. Gold and manually chosen archives retain their explicit feeds.
- In Replay, **Fetch with fallback** uses the first complete session or the single best-covered partial session for inspection. Yahoo minute prices are rounded to the chart precision. Availability depends on the provider's retention window. The India portfolio excludes incomplete or disputed sessions and warns about mixed providers. Conflicting cash records still require review.
- Supported currency pairs are EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD and NZDUSD. No paid archive downloads are requested.
