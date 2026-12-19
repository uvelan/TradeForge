# India research workspace

Choose India, then NSE or BSE. Each exchange retains its last page, symbol and tracked list. Find a stock by typing an exchange symbol and pressing Enter. The active list supports twelve symbols. Use Watchlists to save multiple named lists.

## Chart controls

Market Terminal supports one, two or four panes. Choose the extra symbols from the tracked list. Link interval and cursor to compare matching timestamps. Auto prefers a selected recording or the most recent eligible minute session, then saved daily prices, then a browser CSV. An empty interval stays empty. A sampled quote is not a traded candle.

| View | Inputs and interpretation |
| --- | --- |
| Candlestick | Actual OHLC. Unavailable on close-only samples. |
| Line | Observed closes. |
| Renko | Completed closes with two-box reversals. |
| Point & Figure | Completed closes with a configurable reversal count, initially three. |

Use Box settings to enter a fixed price increment. Auto rounds the mean true range of the first 14 completed OHLC bars to chart precision and anchors at the 14th close. Close-only samples need a fixed size. Synthetic steps retain their originating close and timestamp. A jump can produce multiple steps with one timestamp. These projections are display-only. Return to a time chart for drawings, evidence capture or picking plan levels.

India charts and the replay study picker use the same 17 numerical definitions as Forex, with separate checks for volume. The six volume tools are VWAP, anchored VWAP, OBV, MFI, CMF and volume profile. Session VWAP resets at the venue day boundary. Profile assigns each bar's volume to its closing bin. Tick or observation counts in replay are proxies. Volume tools need volume data and the main Forex price feed carries OHLC only. Studies evaluate up to 5,000 completed bars. Study selections, presets, chart preferences and drawings are local browser settings.

## Company research

Open Fundamentals and choose statement scope, frequency and units. The workspace reads saved issuer history, imported reports, compatible provider statements and dated research facts. Use existing provider controls in Data Library to request fresh company evidence. Coverage depends on provider access, verified units, stock identity and reporting scope. Peer medians use other tracked issuers of the same sector and reporting period. Provider competitors are shown separately.

In Filings, choose one period and enter the issuer ISIN, sector, public source, reporting date and publication timestamp including its offset. Check the amounts and ignored fields in Preview before confirming. A revision must reference the version shown in preview. Earlier records remain available. Verify extracted figures against the original document.

Example CSV with fictional values

```csv
metric,value,unit
revenue,220,crore
net_income,45,crore
debt,20,crore
equity,100,crore
eps,12.50,inr
```

Flat JSON uses the selected monetary unit. Amounts are normalized to INR. Per-share fields are rupees, share counts are units and percentage inputs use percentage points. XML import reads a supported subset of INR XBRL facts from matching periods and contexts. It rejects DTDs and ambiguous duplicate amounts. Convert unsupported taxonomies or multi-entity reports into reviewed, single-period CSV files. The importer does not download documents or validate an exchange signature.

## Scores, filters and alerts

- In Scorecard, adjust a preset or define metric endpoints and weights totaling 100. Contributions interpolate between zero and full points. Reverse endpoints for lower-is-better metrics. Scores require 80% weighted coverage and are normalized by the available weight.
- In Signal Explorer, use AND within groups and OR between groups. Thresholds use INR regardless of display units. Missing evidence cannot pass a comparison. Export the current matches or save the screen.
- In Watchlists, name the alert and choose screen crossings, filing changes or corporate events. The local automation worker checks saved data about once a minute while running. The initial reading establishes the baseline. Review events in the inbox and configure desktop delivery there. A browser-only CSV cannot trigger server alerts.
- In Strategy Builder, choose a saved opening research filter for historical simulation or replay. The screen revision is pinned. The historical session supplies the universe. A report received after the opening cutoff cannot qualify that day, even if its fiscal period ended earlier. An opening filter blocks forward paper use.

Research scores summarize the configured evidence. No order permission is granted by these features.
