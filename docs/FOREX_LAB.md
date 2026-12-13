# Forex Lab · offline research release

Open **Market Terminal → Forex Lab**. The lab compares historical strategy variants using TradeForge's paper execution engine. The defaults leave recurring studies and desktop notifications disabled. No broker, remote model, email or chat credentials are needed.

## First study

1. In Data Library, import completed EURUSD or GBPUSD Dukascopy BI5 files. In [Paper trading](PAPER_PORTFOLIOS.md), create a session with a continuous quote window, set realistic account limits and run it to completion. The source session can have no trades. The research engine reads the sealed tape and starts a fresh account for every experiment.
2. Prepare additional UTC windows with identical initial capital and cost and risk settings. The previous liquidation observation must be strictly before the next start. A halted account's full original tape can also be selected manually. The replay uses its original planned bounds, including observations still unseen when the halt occurred. Keep blind exercises separate.
3. Under **New study**, select up to 24 windows. They are sorted chronologically. Choose up to four ready schema 2 Dukascopy BID strategies in priority order or save a library example. A saved version remains frozen when the catalog changes.
4. Compare one combined portfolio, individual strategies or all nonempty subsets. The ten examples comprise eight fixed-direction gap retest variants across EURUSD and GBPUSD on M1 and M5, and two M5 CRT reclaim plus M1 exact-bar SMT variants. The latter need both instruments and adequate H1 warm-up. All examples use simulated clocks. No strategy profitability is assumed.
5. Set one to five whole basis-point risk caps, such as 25 and 50. No cap may exceed the original per-trade limit. A lower strategy cap still wins. The optional target grid takes up to four whole R multiples. A target override affects exits only and must respect the strategy minimum and valid management thresholds. Leave it empty to retain saved targets. Each candidate keeps separate orders, fees and positions. Limits are 24 candidates and 192 candidate/window pairs.
6. Optional additional slippage uses price points. Additional commission uses USD cents per standard lot per side. Compare costs by running separate studies. The London filter covers 07:00 to 12:00 London time and New York covers 08:00 to 13:00 New York time, end exclusive. These are configurable study choices with local daylight saving rules. Only new submissions are filtered. Protective exits remain active. A time filter by itself does not establish a CISD signal.
7. Choose zero initial training windows for an exploratory in-sample ranking. For walk-forward validation set a positive count smaller than the selected window count. For example, with six windows and two for training, the first choice uses windows 1 and 2 to select a candidate for 3. After testing 3, the next selection uses windows 1 through 3 for 4. The last window is kept out of development. If no candidate qualifies, that test window stays flat.
8. Run the study. Identical names and inputs return the same study. Change the name to start an independent run after cancellation. The API processes one trial per checkpoint in the background. Pause or cancel discards unpublished work. Retry starts at the last committed trial. An abandoned lease becomes reclaimable after two minutes. A long strategy evaluation may take time because it recomputes verified candle prefixes.
9. Open **Reports** to inspect the curve, candidate ranking, trades, loss reasons, costs, instrument and session splits and individual trial evidence. Use **Reproduce from BI5** to verify the original source pins, re-evaluate the study and compare each trial hash and final report. This can take as long as the original run. A failed verification is grounds to withhold the result.

## Interpretation

- Each trial uses the original paper simulator's bid/ask execution, strict later-millisecond entries, order grid, liquidity assumptions, risk controls and liquidation policy. The lab rejects duplicate or overlapping windows. It does not mutate paper positions, issue paper journal events or convert MT5 recordings to executable quotes.
- The score is net USD cents less the larger of worst intraday equity drawdown and peak-to-trough drawdown at window boundaries. Candidates must reach the chosen minimum number of closed trades to qualify for forward selection. Deterministic candidate order breaks ties. An in-sample comparison displays the top row even if every candidate falls below the threshold. Its warning remains visible.
- Walk-forward headline results contain only selected forward windows. Earlier forward windows enter development for later selections. Windows have independent starting balances. The curve adds net P&L without compounding or carrying positions. Intraday drawdown is measured separately. Fees include entry and reductions. Spread and slippage are embedded in prices. Mean R divides each trade's net result by its original planned risk. A zero denominator returns an unavailable metric.
- MAE and MFE use executable bid for longs and ask for shorts, in points over the entire position lifetime. The local comparison model ranks earlier, already closed trades in the same report, strategy version, direction and symbol. It uses circular UTC hour distance plus absolute differences in spread divided by 10, stop divided by 100 and target divided by 200, all distances in points. At most seven matches are included and at least three are needed for descriptive results. Adjusting features changes the comparison set. It does not reprice trades or estimate a guaranteed probability.
- The seeded Monte Carlo bootstrap draws complete windows independently with replacement, preserving same-window correlation and idle windows. It requires three windows and a closed trade. It reports net outcome percentiles, negative-path fraction and a 95th percentile window drawdown. Market regimes, serial correlation and search bias remain limitations. The under-30-trade warning is a descriptive guardrail. A larger count does not prove significance.
- Downloading a report includes frozen definitions and reviews. Individual trial downloads include submissions, rejections, fills, protective events, signal digests and trade excursions. Keep exports local when they contain personal research notes.

## Reviews, automation and health

- Select a trade or the entire study and record a decision, lesson and up to eight short tags. Reviews append to the journal with the report digest. The latest review of each subject contributes to repeated tags. An identical retry creates no duplicate. Refresh a stale review before submitting a revision.
- **Compare future sessions** freezes the comparison recipe for paper sessions created after activation. It applies once per newly completed session. A blank time means on completion. A UTC time batches completions through the latest daily cutoff and catches up when the local API restarts. These runs are individual in-sample comparisons. Incompatible sessions produce a skip notice. Replacing or disabling a recipe affects future discovery. Submitted studies are independent. The worker never schedules broker connections.
- **Inbox and health** contains study completions and failures, skipped sessions, recording alerts, and paper close, halt and rejection events. Read acknowledgements persist. Optional desktop notifications require browser permission and an open app. They summarize new unread events. The inbox remains authoritative. The health check runs SQLite checks and displays free space, study counts, expired leases and interrupted paper accounts.

## Backup, recovery and rollback

Stop both local services before taking a consistent backup of the standard storage layout. The following commands use the project Python environment from the repository root. The backup parent must be outside the source. Each create uses a fresh dated directory. Existing backups and profiles are never overwritten.

```powershell
python -m scripts.forex_backup create .\storage D:\TradeForgeBackups
```

For automated copies, use this same command in Windows Task Scheduler with the project root as the working directory and the full path to the project Python executable. Schedule a quiescent period, check exit status and monitor disk usage. No task is installed automatically. Keep a separate trusted copy of the manifest. Hashes detect damage but are not signatures.

```powershell
python -m scripts.forex_backup verify D:\TradeForgeBackups\<snapshot>
python -m scripts.forex_backup restore D:\TradeForgeBackups\<snapshot> D:\TradeForgeRestored
```

Replace the snapshot placeholder with the directory returned by create. The command covers both standard SQLite catalogs, market-data, the research market archive, AI exports, journal and tick archives. Custom roots or unrelated files outside this inventory must be handled separately. Filesystem links, conflicting roots, changing inputs, catalog mismatch, damaged archives and low free space block publication. Verification is separate from running the app on a restored profile.

Startup adds research job, review and inbox tables and paper and recorder notification triggers. There is no backfill or automatic subscription. Before rollback disable future studies and pause jobs. Back up the current state. Use the previous build with the matching pre-upgrade profile in a separate directory. Later studies and reviews remain in the retained backup.

## Independent Windows handoff

Use full Git history and a clean detached worktree at the PR head. Follow [local verification](LOCAL_VERIFICATION.md) to install locked dependencies and provide the approved read-only T10, paired replay and Midnight sources. Use disposable test storage. Record the remote revision before and after.

```powershell
$base = 'a1eb2b058f9bb1e7604a7cf46675daed2961f591'
git diff --check "$base...HEAD"
if ($LASTEXITCODE) { throw 'Diff check failed' }
python scripts/verify_changes.py --base $base --full --jobs 2
if ($LASTEXITCODE) { throw 'Inspect the verification report' }
```

Run the consolidated suite once. Inspect test_forex_lab.py, test_forex_backup.py and forex-lab.spec.ts in the results. Confirm holdout isolation, reproducibility, multi-strategy subsets, cost stress, target and risk grids, stale leases, rollback, review conflicts, scheduled cutoffs, corrupted sources, mobile layout and unchanged prior workflows. Keep report.json, logs, XML and failures. Treat missing approved sources as blocked. Do not open a broker terminal, enable desktop delivery, install scheduled tasks, change application data, inspect GitHub Actions, modify code or merge.
