# Saved SMT scans and exact replay

Baseline on Windows: `a1b96b6ea30e5b00b1fba107c2f3603fab9754bf` (merged #48).

| Existing operator action | Disposition | Evidence or missing proof |
| --- | --- | --- |
| Advance and rewind EURUSD with a missing peer and a static H1 pane; compare full rebuild | Verified on controlled input | replay-incremental.spec.ts |
| Fit, bookmark, reopen, change tools and timeframe | Verified on controlled input | terminal-shortcuts.spec.ts |
| Draw, drag, lock, undo and reopen Ray and Fibonacci | Verified on controlled input | fib-and-ray.spec.ts |
| Receive bar revisions, fall back to polling, enter replay while live data is pending | Verified with controlled transport | mt5-stream.spec.ts. Actual terminal reconnect remains unverified. |
| Play across a closure using elapsed market-clock time | Unverified | The existing transport advances one observation per timer tick. A clock jump policy and a closure timing test are still needed. |
| Restore named 2–4 pane layouts with independent indicators and styles | Partially verified | Presets already store workspace keys. A cold restart comparison for each pane’s indicators and drawing style remains outstanding. |

Select **Signal Explorer → Bullish SMT**, preview the total, choose a column view and transition order, name the scan and save. Bearish and Confirmed are separate presets. Open a saved name to restore its query. Browser history restores applied filters. Explicitly opening a family revision takes precedence over a prior URL selection. Profile storage retains saved scans across app restarts.

Open a row or its historical transition with the keyboard. **Why it matched** gives the direction and leading market. The inspector retains both pivot sequences, dates, feed and pins. **Open exact replay** resolves the named event and status through the existing verified session service. It requires the recorded decision clock, its matching transition and both archived lanes. A missing peer or an older unbookmarked record leaves the action unavailable. The ordinary recorded chart remains available where supported.

Genuine Windows acceptance used the November 13, 2026 EURUSD and GBPUSD Dukascopy M5 BID partitions in [the pinned inventory](evidence/TF-I10A1-dukascopy-nov13/pin.json). The bullish scan may legitimately match zero. The recorded bearish confirmation uses the 13:20 UTC candle at cutoff 13:25 UTC. Two browser/API processes verified the stored scan, selected family, confirmation revision, both hashes, and rewind through Candidate. The test checks the paper ledger and imported fills in the disposable database. The four viewport tests use controlled data, including a source correction carrying an earlier cutoff.

## Reproduce

```powershell
npm.cmd --prefix frontend run e2e -- replay-incremental.spec.ts fib-and-ray.spec.ts terminal-shortcuts.spec.ts mt5-stream.spec.ts --retries=0
.venv/Scripts/python -m pytest -q research_backend/tests/test_smt_authority.py
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run e2e -- saved-scans.spec.ts --retries=0
.venv/Scripts/python -m scripts.verify_archive_smt_watch --browser
```

The prototype walk exposed a genuine empty bullish scan and established that its sort controls must remain usable. Debugging the mobile escape path showed that dismissing an unmounted dialog lost keyboard focus. The implemented drawer restores focus to the activating row. Independent review identified a future status badge on rewind, an inherited correction clock, stale selection URLs, pagination totals and a paper-journey selector. The regression tests cover the clock, count and focus boundaries. Revert the feature commit to roll back. No schema migration is required.

## Separate gates

The London CISD v1 definitions arrived during this PR. They belong to a separate playbook change. London Killzone, Confirmed Today, Awaiting Close and Unplanned scans require explicit filter, clock and outcome semantics. Premium/discount, NDOG/NWOG and Asia bias require reference and session definitions. PSP requires participating markets, doji and missing-bar rules. Volume-based studies need an attributable volume source. Performance summaries need validated costs and outcomes with denominators. Economic calendar replay needs timestamped releases and revisions. NSE remains downstream of Forex acceptance.

## Independent Windows review with the journal integration

Reviewed PR head `0f8f30a6c11d939527ac7a7a195eb44bf36183da` against main `a0b5ff087599c4b924f68b4a5843f482f92bfcec` in a disposable worktree. At 1440 px, Escape left the inline match inspector open. The correction dismisses the selected match and returns focus to the activating row. The controlled keyboard test now checks dismissal and focus at 320, 375, 768 and 1440 px, including disabled exact replay for missing peer pins and legacy clocks.

The two-process archive test saves a bullish EURUSD M5 scan (oldest first, Data columns), changes the direction field to bearish without applying it, then checks the saved filters after reopening and URL reload. It observed zero bullish matches on each run. The restarted browser also uses the confirmation URL recorded by the first browser. Both runs recovered the primary EURUSD pane with GBPUSD M5 BID, the 13:20 UTC candle and 13:25 UTC cutoff on 13 November 2026, both [partition pins](evidence/TF-I10A1-dukascopy-nov13/pin.json), and the original confirmation revision. One step back showed Candidate and hid the confirmation ID. The disposable database contained zero paper events and zero imported fills.

The controlled API test checks a three-family total on successive pages and on an exhausted cursor. Run the commands above with `TRADEFORGE_COMPARISON_SOURCE_DIR` pointing at the retained research catalog. For combined-tree journal coverage add `research_backend/tests/test_journal_pages.py` to pytest and `journal-filters.spec.ts journal-replay-selection.spec.ts` to the standard Chromium command.
