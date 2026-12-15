# Connected Markets preview

Prepare this branch once with Internet access, then use the offline desk on loopback. No trading account, MT5 terminal, API key, source archive or verification suite is required. The preview installs pinned dependencies in a dedicated environment and builds the frontend in a separate worktree. Use 64-bit Python 3.13, Node 24, npm and Git.

## Windows PowerShell

Start in the TradeForge checkout. Paste the full reviewed commit when prompted. The preflight stops if the remote branch has moved. Keep the printed run directory for subsequent launches.

```powershell
$ErrorActionPreference = 'Stop'
$sha = (Read-Host 'Full reviewed commit SHA').Trim()
if ($sha -notmatch '^[0-9a-f]{40}$') { throw 'Full SHA required' }
git fetch --no-tags origin refs/heads/codex/connected-markets-india
if ($LASTEXITCODE -ne 0) { throw 'Fetch failed' }
if ((git rev-parse FETCH_HEAD).Trim() -ne $sha) { throw 'Branch changed' }
$run = Join-Path $env:LOCALAPPDATA ('TF-' + [guid]::NewGuid().ToString('N').Substring(0,8))
Write-Host $run
git worktree add --detach "$run/src" $sha
if ($LASTEXITCODE -ne 0) { throw 'Worktree failed' }
Set-Location "$run/src"
python -m venv "$run/venv"
if ($LASTEXITCODE -ne 0) { throw 'Venv failed' }
$exe = "$run/venv/Scripts/python.exe"
& $exe -m scripts.market_preview prepare --expect $sha
if ($LASTEXITCODE -ne 0) { throw 'Preparation failed' }
& $exe -m scripts.market_preview start --expect $sha
```

Open [the desk](http://127.0.0.1:4196). Stop with Ctrl+C. To reopen, use the same worktree, interpreter and SHA with the last command only. Keep port 4196 free. The original checkout, storage and running terminal can stay in place.

## Public archives

In the isolated preview, select **India** and its exchange or **Forex**, then open **Public archives** and choose an instrument, date and provider. Switching datasets starts a new replay at the first minute. All sessions are historical. The three index downloads and six mirrored quote files are independent of the optional direct Dukascopy service.

- **NIFTY50, BANKNIFTY and SENSEX** each cover ten sessions from 1–14 December 2026. [NIFTY50](https://github.com/technovusin/nifty50-historical-data/tree/9160009089741cb12427bcdf53f05b2d27292f4f), [BANKNIFTY](https://github.com/technovusin/banknifty-historical-data/tree/e08646548007ab77bf4ffdfd98a7718e9111fc1e) and [SENSEX](https://github.com/technovusin/sensex-historical-data/tree/8c47076dc8cff8db947f9a61243f036edf7e79ef) are published by Technovus Solutions. The importer checks IST opens against Unix seconds and requires every regular minute. The index level is measured in points and volume is aggregated from constituent stocks. Index sessions are excluded from stock screening, portfolio simulation and paper fills.
- **GBPUSD and USDJPY** have two separate sources for 14–16 November 2017. The [community BI5 archive](https://github.com/dcor1/dukascopy-data/tree/1dc09b1b7d97a4b2650cd2fd779b87793ae68c40) covers 13:00–14:00 UTC each day. Its downloader uses the zero-based Dukascopy URL month in filenames. For these six pinned files, each of the 60 bid closes must be within 10 price points of the corresponding independent HistData close. This tolerance applies only to these samples. The check helps catch clock or scale errors. The two sources stay separate.
- The chart shows bid candles. At each completed minute, the quote readout shows the last simultaneous bid and ask, their difference and the number of quotes. Quotes lack local receipt times. The preview keeps minute summaries, not raw tick files. These sessions are for replay only.
- All links refer to third-party archives. Download only for permitted personal research. TradeForge stores the data locally and publishes no raw data with the code. The repository licenses for the index archives are linked in the [NIFTY50 license](https://github.com/technovusin/nifty50-historical-data/blob/9160009089741cb12427bcdf53f05b2d27292f4f/LICENSE) and [SENSEX license](https://github.com/technovusin/sensex-historical-data/blob/8c47076dc8cff8db947f9a61243f036edf7e79ef/LICENSE.txt). No separate redistribution rights are assumed for the quote mirror.

## Public history and limitations

- **NSE** uses [a pinned community archive](https://github.com/gsidhu/nse-intraday-data/tree/c95d7f187c2a317ca6a2287148cf10c50a80e928/2021/FEB). Each RELIANCE, HDFCBANK and INFY file for 1–5 February 2021 must match its Git blob ID and yield 375 consecutive minutes. The importer assumes the 09:16–15:30 IST labels are minute ends and subtracts one minute for TradeForge. It excludes off-session records. This convention and the archive's accuracy lack independent exchange confirmation. No tick order or receipt times are inferred.
- **Forex** loads EURUSD, GBPUSD and USDJPY for 14–16 November 2017 UTC from a [pinned HistData mirror](https://github.com/riknv/fx-m1-data/tree/ed332008dbdd9a853229ed57e9e4f062ff48bd93). These are bid-only M1 bars. The importer converts [fixed EST](https://www.histdata.com/f-a-q/) to UTC. Volume zeros are placeholders. Gaps remain visible. Separately the importer requests one Dukascopy historical hour per pair, EURUSD and GBPUSD on 13 November 2025 at 13:00 UTC. The replay uses saved M1 bars. An unavailable hour is reported separately. This is partial coverage.
- **BSE cash equities** need a separate local CSV. In Replay choose venue, instrument and date. Supply time,open,high,low,close,volume with explicit UTC offsets on minute opens. Never relabel NSE history as BSE.
- Open **Sources and checksums** to inspect public import URLs, raw SHA-256 values, saved session IDs and missing FX hours. This preparation receipt excludes later CSV imports. Data stays in the preview environment. The Linux build only uploads the receipt.
- In **Replay** open a saved session. In **Portfolio** select the latest complete sessions and set the holdout to 4 February 2021. Three development days and two holdout days demonstrate the workflow. All fills, costs and protection rules are simulated. This short window cannot validate a trading edge or historical brokerage tariffs.

Core archive errors and failed integrity checks stop preparation. Network outages on additional sources are listed in Public archives. No artificial prices replace missing downloads. To start a separate CSV-only profile, use a fresh environment with `--data csv` on the prepare command. For generated demonstration sessions explicitly choose `--data synthetic`. Keep each mode and revision in a separate environment. Broker requests, model calls and automatic workers are disabled in this preview.


## Market history and Calendar

The public profile prepares two additional views. The first preparation requests hundreds of small public files. Network access is confined to preparation and explicit sync. The running preview reads its local database. Start with a new environment when changing the reviewed SHA.

- **Market history** gives date filters, a close chart and a paged table with source dates and checksums. Stock prices are in INR. The roster is a [NIFTY 500 snapshot](https://github.com/aditya-jha/nse-historical-membership) with separate reconstructed membership intervals. A missing interval is unknown. The list omits former constituents and cannot establish a survivorship-free universe. Prices can include vendor adjustments and revisions. Index levels are in points.
- [Indian history](https://github.com/aswinv90/indian-market-historical-data) supplies stock prices, sector and benchmark indices, India VIX, INR gold, policy effective dates and corporate actions. Personal non-commercial research only. The terms are downloaded and displayed in the preview. [NSE archive](https://github.com/sanoramv/Sector-Dashboard) supplies separate OHLC histories without volume for BAGMANE, BIRET, EMBASSY and HEGAM, as well as archived corporate announcements. [NSE Daily OHLCV](https://github.com/Chaudharyrohit2506/nse-daily-ohlcv) supplies ICICILIFE with an exact EQ series and ISIN check. No predecessor symbols are spliced into these histories.
- [Global index history](https://github.com/VatsalSin/Stock-Market-Indices-Dataset) supplies historical DJIA, Hang Seng and Nikkei 225 series. [Gold](https://github.com/datasets/gold-prices) supplies monthly USD values. Indian gold uses its original observation dates. Check each source's final date. No interpolation, currency substitution or daily-to-minute conversion is performed. The chart spaces observations evenly.
- **Calendar** separates the [RBI meeting schedule](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422) for FY 2026–27 and [FOMC meeting dates](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) for 2026 from policy effective dates, ex-dates and actual disclosures. These calendars are fixed snapshots. The importer also reads dated shareholding disclosures for ten stocks and tries the [NSE feed](https://www.nseindia.com/rss-feed). Archived and direct announcements may have different coverage. Publication times are shown in IST where available. Reference records stay separate from replay inputs, scoring and orders.

## Incremental downloads

Run in the same detached checkout with the preview interpreter. Use the full reviewed commit from preparation. These commands work on Linux with the equivalent venv interpreter.

```powershell
# Resume incomplete imports and poll the public announcements feed.
& $exe -m scripts.market_preview sync --expect $sha

# Get the latest upstream versions of the supported historical catalogs.
& $exe -m scripts.market_preview sync --expect $sha --latest

# Refresh only the selected stocks or category.
& $exe -m scripts.market_preview sync --expect $sha --latest --group equities --symbols RELIANCE INFY
& $exe -m scripts.market_preview sync --expect $sha --latest --group events
& $exe -m scripts.market_preview sync --expect $sha --latest --group benchmarks
```

Sync skips cached immutable files, checks upstream stock blob IDs when available and uses conditional downloads. A changed file is fetched as a whole. Replacements are committed per source. Failed downloads retain the last successful version and are flagged. A shortened price series needs review before replacement. Reload the browser after sync. The original build receipt remains a preparation snapshot. Minute replay sources, fixed meeting dates and the legacy international index dataset stay pinned. The latest option uses GitHub's public API and may be rate limited. No credentials are needed.
