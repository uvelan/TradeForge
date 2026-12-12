# Saved selection verification

Reviewed and fetched `ec5407937cc9cd3fd716e41694654715c33bd667`. Tested source and tests at `2e71565d804af5b1a24fc37d73eca39d23dd52ac`. Subsequent documentation only. All checks were local.

[Browser evidence](selection-fixtures.json) includes full pin IDs, snapshot IDs, reopened plans, downloaded ZIP package IDs and cutoffs, prompt hashes and candle arrays. Values and arrival schedules below are controlled fixtures. OHLC values from the direct API fixture and the browser fixture differ. Neither represents a broker quote.

## Before and after

HTTP triples below mean Load / Bar replay / Freeze. The browser uses December 9, 2026 EURUSD M1 with UTC start 10:20 (1796811600). Winter MT5 uses native start 12:20 (1796818800), end 12:30 or 12:31 (1796819400 or 1796819460). Dukascopy uses UTC directly. The June 11 GBPUSD control uses 13:20–13:31 native. The times in the cutoff column are UTC.

| Case | Starting observation | Corrected behavior | Cutoff and writes |
|---|---|---|---|
| Receipt at 10:29:15 for 10:29 open | Direct snapshot 201, pin 0ab822537b | 409 on snapshot | No snapshot. Seeded immutable legacy evidence returns 409 on new plan, export, review and assessment. No new plans or steps |
| Explicit open candle at 10:30 | Snapshot 201 on review. The initial test writer omitted this field until the schema was made explicit | 409 on either lane | No snapshot |
| Edit until 10:31 → 10:30 | Chromium left Bar replay enabled. Review reported stale end 1796812260 | Both starts and capture blocked pending Load. After Load 200/201/201, opens 10:20–10:28 | Quick 10:29, Freeze 10:30. Plans TD-843ED2840781 and TD-6BD69ED59577, ZIP and prompt agree |
| Clear or change provider | Review reported stale fields after clear | All four controls clear. Both provider directions tested. 10:31 yields 200/201/201 and opens 10:20–10:29 | 10:31 on both. Winter plans TD-DBB703D73B15 and TD-4D46C46C9120 |
| Future shard B at 10:30, capture 10:30 | 200/201/201 with B incorrectly pinned on first two | 200/201/201 with only A, even with B damaged. At 10:31 damage returns 409/409/409 | Ten A bars, open prices 16–25. No out-of-range pin |
| Conflicting 10:29 open 25.5 received 10:32 | 200/201/409 | 409/409/409 in either order | Zero sessions. Identical overlap retains both contributors once per timestamp |
| Ninth receipt after tenth | 200/409/201, no recovery code | 200/409/201. X-Replay-Error NON_PREFIX_RECEIPTS offers an explicit Freeze with the original request plus window_bars=5000 | 10:28 bars 1–8, 10:30 bars 1–8 and 10, 10:31 all ten. Navigation zero steps, assessment one |

API A/B pin prefixes for future and conflict respectively are Dukascopy a016b6301586 / 8192ccd084ef / 1264b5d8b7f3 and MT5 0c0413e3f383 / 6a8a8c3f9128 / 2264915910f3. Use pytest -s for the complete IDs. The browser tests compare actual candlestick series, verify the saved checkpoint and read the downloaded manifest. Restart probes use a separate Python process. The direct late-receipt test distinguishes an invalid snapshot from a valid ten-bar snapshot viewed through an earlier nine-bar plan cutoff.

## Local reproduction

PowerShell in the existing PR checkout. Commands run separately. The concurrent main browser run used ports 8018/4198 and the initial additional browser suites used 8017/4197. The final availability and bookmark runs used default ports with isolated output. All Playwright runs used zero retries.

```powershell
$env:Path="K:\Projects\TradeForge\.venv\Scripts;"+$env:Path
$env:TRADEFORGE_E2E_PYTHON=(Get-Command python).Source
$env:PYTHONPATH=(Get-Location).Path
git status --short
git rev-parse HEAD
python -m pytest -qs research_backend/tests/test_saved_selection.py research_backend/tests/test_selected_slots.py research_backend/tests/test_chart_snapshot_lanes.py research_backend/tests/test_utc_range_selection.py research_backend/tests/test_same_day_replay.py research_backend/tests/test_native_replay_window.py research_backend/tests/test_workspace_tools.py research_backend/tests/test_blind_archive_availability.py research_backend/tests/test_range_position_review.py
python -m pytest -q research_backend/tests/test_mt5_recorded_cutoff.py research_backend/tests/test_mt5_time_domains.py research_backend/tests/test_midnight_calendar_archive.py research_backend/tests/test_midnight_calendar_wiring.py research_backend/tests/test_midnight_run_history.py research_backend/tests/test_saved_midnight_strategy.py research_backend/tests/test_midnight_strategy_plan.py
python -m pytest -q
python -m pytest -q -rs
Set-Location frontend
npm ci
npm test
npm run build
npx playwright test --config playwright.availability.config.ts --retries=0 --output=../storage/selection-recheck-availability
npx playwright test --config playwright.receipt.config.ts --retries=0
npx playwright test --config playwright.playback.config.ts --retries=0
npx playwright test --config playwright.bookmarks.config.ts --retries=0 --output=../storage/selection-check-bookmarks
npx playwright test --config playwright.recorded-clock.config.ts --retries=0
npx playwright test --config playwright.mt5-clock.config.ts --retries=0
npm run e2e -- --retries=0
Set-Location ..
git diff --check ec54079
python scripts/verify_saved_midnight_browser.py --data "K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1" --out "storage/selection-2e71565-alone"
```

## Results and limitations

- Focused backend 116 and 42 passed. Full backend 1,582 passed initially and 1,584 passed after adding two restart cases. Both runs skipped the POSIX FIFO test on Windows and two tests requiring TRADEFORGE_T10_SOURCE_STORAGE. Starlette warned about TestClient's httpx dependency.
- npm ci reported zero vulnerabilities. 56 unit tests passed. TypeScript and production build passed with chunk-size and module-directive warnings.
- Playwright passed 26 availability, 1 receipt, 3 playback, 2 bookmarks, 21 recorded-clock, 2 MT5-clock and 252 main tests. Node warned about NO_COLOR with FORCE_COLOR. During development the dirty capture button was missing instead of disabled and one browser wait timed out. Concurrent Playwright runs also lost traces when the main suite cleared its output directory. Final isolated output runs passed without changing assertions or timeouts.
- Midnight browser verification passed all six checks in isolation. Two concurrent runs timed out waiting five seconds for the reopened synthetic plan, also seen in the starting checkout's local logs. The recorded MetaQuotes-Demo historical replay returned GBPUSD June 8 strict case 9943bf8fd1e2e68f4cf1 at 1780900560 with zero trades before and after. The qualifying saved plan and restart are synthetic fixture evidence. No broker was used.
