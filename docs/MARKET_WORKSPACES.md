# Forex and India workspaces

Use **Panes** above the charts on the dashboard or in **Market Terminal** to show one, two, three or four charts. On desktop, three panes place the primary chart across the top and two below. Four use a 2 × 2 grid. Narrow screens stack the charts. Forex, NSE and BSE remember separate choices in this browser. Archive replay keeps the layout captured with the replay until you exit.

Use each chart’s symbol and interval controls to compare different instruments or different timeframes for one instrument. Pane 1 also controls the main workspace instrument. In India, use **Find symbol** to add a stock to the current exchange’s watchlist. **Link interval & cursor** is optional. In Forex, **Unlink panes** switches off instrument and timeframe synchronization if enabled. Historical Yahoo charts support daily, weekly and monthly periods only.

Drag a border between charts to resize them. In a four-chart layout, the top and bottom pairs have independent vertical borders. The horizontal border changes both row heights. Double-click a border to reset it, or focus it and use the arrow keys to adjust it and Enter to reset. This browser remembers the sizes for each layout.

Click **Maximize pane** next to a chart’s instrument controls to fill the chart area. Click **Restore pane** or press **Esc** to return to your previous layout with the same instruments and intervals.

## Switching markets

Use **Forex** or **India** in the header. The full app starts in Forex on a clean profile. The isolated market preview starts in India. Each remembers its own last market. Saved plan, signal and Midnight links open the matching Forex tool. If the requested plan revision is missing, Trade Planner reports it instead of displaying another revision.

| Task | Forex | India |
| --- | --- | --- |
| Start research | Overview, Market Terminal, Signal Explorer, Trade Planner | Select NSE or BSE, then Feed, Screener or Research |
| Load prices | Data Library or Market Terminal → Connected markets → Data and practice | Data and practice for listings, calendars and downloads, then Replay |
| Build and test rules | Strategy Builder, Strategy Lab and Forex Lab | Portfolio → Cash strategy versions and walk-forward tests |
| Practice and review | Paper trading, Recordings, Learning Journal, AI Review Center | Portfolio for paper accounts, audit and linked journal entries. Data and practice for coaching |
| Provider access | Connected markets → Broker for optional OANDA practice | [Settings for Kite login and NSE/BSE quotes](CONNECTED_MARKETS.md#connect-kite-from-india-settings). Broker for read-only monitoring. Data and practice for Upstox checks |

The desk keeps separate watchlists, active symbols, tabs, chart layouts, last queued download IDs and recording lists for FX, NSE and BSE. A previously shared download ID stays in browser storage under `tf.archive.job`. Paste the original ID into **Job ID** to inspect an older job. Cancel or resume a job from its own venue. A batch spanning multiple venues can be inspected from the desk, but its controls require the original unscoped API. Import research evidence in separate JSON files for each venue. The exchange selector remembers the last Indian venue. Save drafts before changing workspaces. Unsaved editor forms are temporary. If browser storage is full or blocked, copy new job IDs before leaving the desk. Layouts, replay positions and selections may be lost.

The workspaces share the local profile, storage, learning journal and server. This is a navigation and data-selection boundary. It provides no separate users, credentials or permissions. Changing markets does not close positions, cancel downloads, clear emergency locks or stop a background recording. Return to the originating venue to manage it. The connected desk allows one active recording per profile.

## Feature gaps by market

This inventory compares the repository's implemented paths, release guides and evidence at the PR #75 merge. An unverified provider or missing dataset is listed separately from an absent feature. No external product specification was supplied.

### Forex

| Area | Available | Missing or limited |
| --- | --- | --- |
| Instrument coverage | Seven pairs in the connected FX desk. The standalone Dukascopy hour importer supports EURUSD, GBPUSD, USDJPY and XAUUSD. | No universal instrument universe across connected feeds, chart history, recorded practice and strategy evaluation. OANDA practice tickets are restricted to EURUSD and GBPUSD. |
| Desktop and offline use | Windows MT5 adapter, saved MT5 and Dukascopy replay, CSV and offline fixtures | The offline launcher cannot run live MT5 discovery, streaming or new MT5 captures. Sampled prices cannot recover all intervening ticks. |
| Research | Saved strategies, cross-window evaluation, walk-forward selection, Monte Carlo and exit stress tests | Forex Lab uses eligible sealed windows, up to 24 windows and four supported strategy versions. Independent windows do not compound balances or carry positions. Saved historical ticks cannot prove live receipt ordering. |
| Operations | Scheduled local jobs, inbox, recording recovery and optional desktop notifications | No desktop notification delivery from a closed browser. Local automation needs the API running. An imported hour can still have gaps. |
| Verification | Synthetic, public and recorded fixture coverage | Private T10, paired restart and original Midnight recordings still need their source archives. The optional EURUSD and GBPUSD hour on 13 November 2025 at 13:00 UTC was available on one hosted run and absent on others. |

Sources include the [Forex release guide](FOREX_RELEASE.md), [Forex Lab](FOREX_LAB.md), [connected instruments](../research_backend/app/markets/contracts.py), [hour importer](../research_backend/app/dukascopy_source.py) and [practice ticket checks](../research_backend/app/markets/tickets.py).

### India

| Area | Available | Missing or limited |
| --- | --- | --- |
| Instruments and history | NSE and BSE cash equities, index replay, dated registers, membership filtering and historical queue | No futures or options workflow. The pinned public sample holds ten NSE equities over five intraday sessions each. The separate 500-company daily catalog does not supply full intraday coverage. BSE daily reference data cannot supply intraday fills. |
| Calendars and identity | Built-in NSE dates for 2022–2026 and selected BSE special sessions, cited imports, manual overrides, dated ISIN checks | Remaining BSE dates and 2027 need verified schedules. Complete delisting, rename, membership and sector histories require dated source material. |
| Research inputs | Filing and event imports, historical news fallback, company metrics, retrospective action adjustments | No guaranteed fresh NSE RSS or exhaustive point-in-time fundamentals, pre-release consensus and corporate actions. Archive items cannot count as current news. |
| Cash simulation | Shared-capital backtests, walk-forward, forward paper, displayed-depth limits and frozen replay | No full order-book matching or exchange queue reconstruction. Latency and displayed size require forward observations. Historical candles cannot reproduce them. Up to 500 saved stock-days per portfolio request and 100 for discovery. |
| Strategy assistance | Local model drafts for signal, side, window, volume and structure with explicit review | No unrestricted strategy generation, autonomous risk changes or auto-deployment. A configured local model and independent validation are required. |
| Verification | Offline replay, venue checks, audit and journal linkage | Actual provider entitlements, complete market-day recordings and multi-week paper results remain unverified. |

Sources include the [India release guide](INDIA_RELEASE.md), [cash simulator](../research_backend/app/markets/portfolio.py), [calendar](../research_backend/app/markets/calendar.py), [connected desk](CONNECTED_MARKETS.md) and [independent findings](implementation/PR75-INDEPENDENT-REVIEW.md).

### Shared limits and follow-up

- **Data first.** Track incomplete periods by provider and instrument. Obtain the private fixtures and dated exchange inputs before making coverage claims.
- **Operational evidence.** Test restoration of an accumulated profile in an isolated location. Exercise a real market day and compare multiple weeks of paper observations with held-out data.
- **Workspace separation.** There is no independent per-market database, journal access policy or simultaneous connected capture per market. These would require changes beyond the workspace switcher.
- **Execution boundary.** Real-money routing remains disabled. India is read-only and paper only. The optional Forex practice adapter requires separate configuration. No real or demo order is needed to verify navigation.
