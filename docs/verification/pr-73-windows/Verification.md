# PR #73 · Independent Windows verification · FAIL — hold approval

14 December 2026, 14:37:15 to 15:05:35 IST. The one consolidated execution took 1,699.47 seconds wall time (1,699.19 runner seconds). **13 of 14 jobs passed, one BLOCKED, exit 2**. No repository test failed. The separate launcher smoke assertion failed on six console errors. This counts as FAIL under the requested any-failed-assertion rule. All six were local HTTP 503s consistent with the disabled MT5 adapter. This does not establish a trading defect. Even excluding that overbroad diagnostic assertion, the consolidated result is BLOCKED and cannot qualify for PASS.

## Published evidence

[Download the verification records](records.zip) for the runner JSON, per-job logs, nine XML files, individual cases, launcher diagnostics and before/after inventory hashes. Paths in the report refer to archive members. Personal paths and hostnames are masked, and inventory filenames are hashed. Raw traces, full-size source inventories, local diagnostic scripts and historical readbacks remain in the original local archive.

The original PR73-evidence.zip is 225,441,704 bytes with SHA-256 581b969a1337391ebb313b3817be228d6fcd09a4db6421c7b73ea50b0d5a3b0f.

[Catalog](catalog.png) · [Coach](coach.png) · [Simulator](simulator.png) · [Forward account](forward-mobile.png) · [Forward review](forward-review-320.png) · [Mobile coach](coach-mobile.png) · [Mobile simulator](broker-mobile.png) · [Tick quality](quality-320.png)

## Revision and reproducibility

Expected, actual detached, remote branch and PR head before and after all matched `176e4a0c0c347288bf48dc64d5bf0938d175a210`. Baseline and merge base `3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf`. Full history, 579 commits, clean detached tree. Repository https://github.com/uvelan/TradeForge, PR https://github.com/uvelan/TradeForge/pull/73. The evidence-only commit followed verification. The tested revision excludes it.

Windows NT 10.0.26300.0, Python 3.13.14 x64, Node 24.14.0, npm 11.1.0, Playwright 1.65.1, launched Chromium 159.0.8154.6. Validated external venv and lock checks, clean npm install, guarded Python imports and disposable per-job storage. See preflight.log, locks.log, setup.log, sources.log and timing.json. Original per-job command lines, timing, ports and SHA fields are in jobs/report.json. Browser suites used one worker, no retries and unchanged timeouts.

    git fetch -q origin refs/pull/73/head codex/forward-review
    git worktree add --quiet --detach <worktree> 176e4a0c0c347288bf48dc64d5bf0938d175a210
    git diff --check 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf...HEAD
    python -m pip check
    cd frontend
    npm.cmd ci
    npx.cmd playwright install chromium
    cd ..
    python scripts/verify_changes.py --base 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf --full --jobs 2
    $verificationExit = $LASTEXITCODE

## Original results

|Job|Status|Passed tests|Failed|Skipped|Seconds|Exit|
|---|---|---:|---:|---:|---:|---:|
|default|PASS|253|0|0|1137.63|0|
|backend|PASS|1973|0|1|1698.33|0|
|unit|PASS|56|0|0|4.88|0|
|build|PASS|—|0|0|19.06|0|
|restart|PASS|—|0|0|13.72|0|
|recording|PASS|25|0|0|134.35|0|
|availability|PASS|33|0|0|138.95|0|
|receipt|PASS|1|0|0|8.17|0|
|playback|PASS|3|0|0|21.18|0|
|bookmarks|PASS|2|0|0|21.76|0|
|recorded-clock|PASS|21|0|0|84.65|0|
|mt5-clock|PASS|2|0|0|13.41|0|
|paired|PASS|2|0|0|25.85|0|
|midnight|BLOCKED|—|0|0|0.00|not started|

**2,371 passed, 0 failed, 1 skipped, 1 job blocked.** The only skip was tests/test_terminal.py:134, the Windows-inapplicable POSIX FIFO fixture. One nonfatal Starlette deprecation warning. Build and restart are checks outside the test count. Jobs overlap. See cases.json for individual XML records. Totals exclude launcher diagnostics and supplemental Midnight results.

## First-attempt evidence and limitations

1. **Missing staged source.** The original inventory script verified 639 Midnight files including the manifest and copied them with hash verification before the run. At the Midnight preflight, scripts/verify_changes.py:197–200 found no directory at the configured path in sources.log. The staging directory was absent on inspection. The removal mechanism is unknown. The original data remained intact. Reproduce this gate by providing a missing TRADEFORGE_MIDNIGHT_QUOTES path to the full command above. No test process ran for that job and no failure trace exists for a missing-directory preflight.
2. **Supplemental completion only.** I staged a new read-only copy of the approved original under approved73 and ran the previously unstarted script once. No consolidated rerun or repeated test. All six checks passed in 65.19 s, exit 0. Historical, relocated, controlled fixture, reopen and unrecognized-manifest phases remain distinct. See midnight.log, midnight-source.log and midnight-first-execution/. Both 639-file hash checks passed. This does not change jobs/report.json.

       python scripts/verify_saved_midnight_browser.py --data <approved73> --out <fresh-output>

3. **Launcher diagnostic.** Use a fresh standard disposable storage layout and the offline guard. With both ports free, run the commands in launcher/commands.log. Set NODE_PATH to the worktree frontend/node_modules. The supplemental smoke.cjs opens catalog, terminal, coach and broker simulation. Line 27 asserted zero console errors and returned exit 1 (6 versus 0). This assertion was mine. The requested check was for unexpected errors. All six messages correspond to local guarded MT5 symbols, candles or stream endpoints returning 503. No other error or JavaScript exception appeared. No repeat. See launcher/browser.log, browser.json, last-page.png and the three page screenshots. No Playwright trace was configured for this separate script. No repository browser test failed.

## Launcher and restoration

|Step|Result|Seconds|
|---|---|---:|
|terminal check|Exit 0|0.67|
|terminal background|Exit 0|8.14|
|Browser navigation and console assertion|Exit 1 as detailed above|1.97|
|Read-only draft probes|Exit 0|0.34|
|terminal stop|Exit 0|0.67|
|forex_backup create|Exit 0|0.29|
|terminal restore-check|Exit 0, verified and restored 3 files|0.27|

The two built entry points / and /catalog.html and both health endpoints /api/health and /research/api/health returned HTTP 200 at 127.0.0.1:4180. Research reported execution_enabled=false. /api/mt5 reported DISCONNECTED. Coach opened and Broker simulation listed 17 scenarios. The launcher was stopped using only its new profile. No operational installation, upgrade, terminal connection or real order was attempted.

## Feature matrix

|Area|Verified evidence|Boundaries|
|---|---|---|
|Forward review|12 backend cases and browser export. Partial exits count as one, each fee once, journal corrections, concurrent saves, stale evidence, atomic rollback, separate-process digest equality, automated baseline kept separate. Controlled 50,000 units, $10,000 to $9,990, −$10 on $50 risk = −0.2 R. Export verified one entry and close and two lesson versions.|Two accounts +1,000 and −1,500 cents yield net −500, closed drawdown 1,500, 1/2 wins = 50%, expectancy −250 cents, profit factor 0.6667. Closed drawdown is not intratrade drawdown.|
|Learning Coach|All 11 objectives, 22 correct/incorrect trials, reasoning before feedback, history, journal linkage, concurrency, stale links, rollback, clock reversal, ten-minute missed review and level intervals, browser reload and process restart.|Confidence passed in the attempts and stored in code. All possible confidence transitions were not individually tested.|
|Broker simulator|12 blocked scenarios with zero events and five lifecycle cases. BUY and SELL, fills, split, cancellation including 1,000 filled and 2,000 unfilled, rejection, stale/future quotes, spread, deviation, closure, disconnect, emergency, exposure, loss, busy, unknown account and currency. Input bounds, duplicates, paging, receipts, tamper checks and restart. See test_practice_bundle and test_broker_contracts.|Synthetic isolation only. No live venue or credentials.|
|Draft assessment|Three strictly prior losses and withheld insufficient sample, draft clears after edits. Launcher probes independently confirmed 20 pips × $10 × 0.25 lots = $50 and 33.33% / 25% gross break-even at 2R / 3R. Negative risk and 1e−80 equity returned 422. No routing and empty trade list before and after.|Code checks exact symbol, side, timeframe, session and trimmed case-insensitive strategy name, not a version ID. No exhaustive cross-product of historical mismatches tested.|
|Recorded market|Gap and empty-lane diagnostics, duplicate and late evidence, M2/M3/M10 partial and observed slots, single-sided reclaim and strict engulfing. Hidden next close 1.09 revealed after answer, one chart journal entry, reload. Incremental replay matched rebuild with gaps and rewind.|RecordedCandles sparse-tail fallback reviewed in code. A dedicated exact-pixel oracle for that particular component across every sparse rewind was not identified.|
|SMT and Midnight|Strict recorded exact pair required alignment_bars=0, missing manifest rejected and incompatible cutoffs refused. Batch GBPUSD fixture guarded against live path, repeated identity and zero trades. Six separate saved Midnight checks passed.|research_batches.py enforces inclusive 31-day maximum, historical NY dates, GBPUSD/AUDUSD symbol whitelist, unique symbols, saved version and recognized pin. Exact 31/32-day boundary and two-symbol isolation in one batch were code-reviewed, not separately demonstrated by that fixture.|
|Paper execution|Historical and forward protection rejected widening and crossed levels. Earlier queued tick retained old stop. Identical retries return the stored receipt. Later eligible quote activated protection. Partial capacity left 40,000 unpriced, no artificial net. Slippage and fee stress delta −150 cents. BUY/SELL rollover charged once. Exit studies reproduced without changing original review.|Existing break-even, trailing and partial-exit coverage passed. No exhaustive combination of simultaneous trailing and manual updates.|
|Synchronization|15 forward cases. Single-window preview rechecked at 110025, duplicate submission left one pending order, later fill 110040. Persistent or multiple windows blocked with 409. A concurrent halt prevented orders and exposure. forward-desk.spec.ts passed in 9.3 s.|Controlled scheduling and fixture prices.|
|Keyboard shortcuts|terminal-shortcuts.spec.ts passed in 9.18 s at unchanged 30 s limit. Focused fit, timeframes, Fibonacci and Escape, no unintended drawing writes, DUKASCOPY_SAVED persisted on reload. Fresh browser context restored pane 2, earlier GBPUSD H1 candle and ahead cutoff.|Mock checkpoint in this browser case. Paired restart separately reopened both source orders.|
|Existing workflows|Default 253 and recording 25 passed. Terminal, imports, indicators, Fibonacci, drawings, multi-pane layout, Strategy Builder, strategy automation, Forex Lab, portfolio, forward, operations schedules, backups, journal, saved MT5, same-day replay, receipts, blind playback, bookmarks, frontend units and build. Mobile assertions include 320 px coach, simulator, review and quality panels.|See cases.json and the nine XML files for exact scope. No real-time or profitability inference.|

## Data and shutdown

The original 649-file inventory (517,290,559 bytes) matched before, after the consolidated run and after supplemental checks. SHA-256 a3f72a714b316f455394828fb9d820b75d3856ba246e24d2e353008b00a76387. The copied T10 and paired sources retained their recorded hashes. Original CSVs, database sidecars and recorded quotes were not used as writable test storage. The missing first staging copy is a verification-environment discrepancy, not evidence that any original changed.

Both T10 numerical symbols passed. Both paired replay orders reopened. Recorder restart preserved 39,692 ticks including 122 late arrivals and 42 frame checks per process. See jobs/restart/run.log for hashes.

Original checkout HEAD, status and local edit fingerprints matched. Detached worktree remained clean. All 28 assigned ports and 4180/8000 had zero listeners. Managed control receipt removed and no matching verification processes found. The supplemental helper used dynamic loopback ports, checked through helper cleanup and process inspection rather than individual port logs. See final.log. PR #73 was left open. No full rerun, extended timeout or changed repository assertion.

**Recommendation** — hold approval under the supplied criteria. A clean consolidated exit 0 is absent. Preserve the first evidence and establish why the staging copy disappeared before any newly authorized cycle. Classify the offline console responses explicitly before using a blanket zero-error smoke assertion.
