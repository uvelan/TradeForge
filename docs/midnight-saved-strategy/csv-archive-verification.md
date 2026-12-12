# CSV replay and candle archive integrity

PR #61 started at `31098ef9494acfaaaa02f0c256892c40c18ab7b3`. The tested code revision is `eb71b57e5e6096142e57f312d47161e5d9229ef7`. The delivery adds only this report and [fixture readbacks](csv-archive-fixtures.json) after the tested code. All verification was local.

## Controlled observations

The CSV prices are synthetic. The public upload exercised the CSV importer. The optional metadata and overlapping rows came from the internal archive writer in separate temporary catalogs. These observations make no claim about the state of anyone's existing files.

| Case | Before | After |
|---|---|---|
| EURUSD BID M1, Jan 2 2025, 10:20–10:30 UTC | Quick snapshot 201, zero blind lanes. Freeze one lane | Both 201, one lane of ten bars. Plans TD-C1F82086123D and TD-628C8A050A2C. Pin 27d2b9fb1c58 |
| M5 derived from 30 M1 rows, Jan 3, 10:20–10:50 UTC | Quick snapshot 201, zero blind lanes. Freeze one lane | Both 201, one lane of six bars. Plans TD-34974B8702B1 and TD-6546FF8DFE78. Pin d805f9a121ac |
| Only the tenth row reports a 10:31 receipt | All ten appeared by 10:30 | Load, quick and Freeze show nine at 10:30 and ten at 10:31 on both providers |
| Only the last row sets closed=false | Tenth row incorrectly visible | Nine bars at both cutoffs on all three paths |
| Only first row sets closed=true | Review reported one eligible bar | All ten at both cutoffs. Missing flags default to true on new writes |
| String flag or malformed receipt | A truthy string could pass replay filtering | Writer rejects before publication. Malformed legacy rows return 409, no sessions |
| Same open and OHLC with conflicting receipts | Direct snapshot 201 despite Load and both replays returning 409 | Snapshot 409 before insert. Identical duplicates preserve both pins and one bar per open |

M1 opens run through 10:29 and nominal receipts through 10:30. M5 opens run through 10:45 and receipts through 10:50. OHLC is 1.10001 / 1.10003 / 1.10000 / 1.10002. The chart, plan, downloaded ZIP and blind prompt agreed at End. Quick replay also checked the first bar, rewind to midpoint, checkpoint resume after reload and restart. The two-instrument case checked three M5 bars per pane at 10:35 UTC on January 6. Each single-lane review had zero assessment steps before assessment and one afterward.

For Dec 9 2026 M1 writer cases, opens were 10:20–10:29 UTC. The final OHLC was 25 / 26 / 24 / 25. Dukascopy uses UTC, MT5 winter labels add 7,200 seconds. The actual last delayed receipt was 1796812260 UTC or 1796819460 native. The fixture file contains full IDs, checksums, read-back rows, ordered HTTP results, snapshot IDs and blind hashes. The feed predicate alone never authorizes paper fills. Server-side import, quote and execution checks remain unchanged.

## Reproduction

Run from the isolated checkout in PowerShell. The first block is only for the starting revision. The downloaded patch applied without edits. The red tests exited 1 as expected with 6 failed and 2 passed in Python and 2 failed and 2 passed in Chromium. Dependency installation and patch checks exited 0.

```powershell
$env:Path="K:\Projects\TradeForge\.venv\Scripts;"+$env:Path
$env:TRADEFORGE_E2E_PYTHON=(Get-Command python).Source
$env:PYTHONPATH=(Get-Location).Path
git apply --check "$HOME/Downloads/TradeForge_PR61_Regression_Tests.patch"
git apply "$HOME/Downloads/TradeForge_PR61_Regression_Tests.patch"
python -m pytest -q research_backend/tests/test_saved_selection.py -k "late_optional_column or selected_overlap_receipts"
Set-Location frontend
npm ci
npx playwright test --config playwright.availability.config.ts --retries=0 -g "CSV evidence" --output=../storage/csv-red
Set-Location ..
```

Run on the tested revision using fresh output directories. Each final command exited 0. The initial main browser run used isolated ports 8018 and 4198. The final run used the defaults.

```powershell
python -m pytest -q research_backend/tests/test_saved_selection.py research_backend/tests/test_selected_slots.py research_backend/tests/test_chart_snapshot_lanes.py research_backend/tests/test_utc_range_selection.py research_backend/tests/test_same_day_replay.py research_backend/tests/test_native_replay_window.py research_backend/tests/test_workspace_tools.py research_backend/tests/test_blind_archive_availability.py research_backend/tests/test_range_position_review.py
python -m pytest -q research_backend/tests/test_historical_csv.py research_backend/tests/test_historical_import.py research_backend/tests/test_forex_coverage.py research_backend/tests/test_plan_paper.py research_backend/tests/test_decision_reviews.py research_backend/tests/test_mt5_stream.py
python -m pytest -q -rs
Set-Location frontend
npm test
npm run build
npx playwright test --config playwright.recorded-clock.config.ts --retries=0 --output=../storage/verified-recorded-clock
npx playwright test --config playwright.mt5-clock.config.ts --retries=0 --output=../storage/verified-mt5-clock
npx playwright test --config playwright.receipt.config.ts --retries=0 --output=../storage/verified-receipt
npx playwright test --config playwright.bookmarks.config.ts --retries=0 --output=../storage/verified-bookmarks
npx playwright test --config playwright.playback.config.ts --retries=0 --output=../storage/verified-playback
npx playwright test --config playwright.availability.config.ts --retries=0 --output=../storage/verified-availability
npm run e2e -- --retries=0 --output=../storage/verified-e2e
Set-Location ..
New-Item -ItemType Directory -Force storage/csv-offline | Out-Null
Set-Content storage/csv-offline/sitecustomize.py 'import sys; sys.modules["MetaTrader5"] = None' -Encoding ascii
$env:PYTHONPATH=(Resolve-Path storage/csv-offline).Path+";"+$env:PYTHONPATH
python -c "import sys; assert 'MetaTrader5' in sys.modules and sys.modules['MetaTrader5'] is None"
if($LASTEXITCODE -ne 0){exit 1}
python scripts/verify_saved_midnight_browser.py --data "K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1" --out "storage/csv-midnight-offline-eb71b57"
git diff --check 31098ef HEAD
git status --short
```

## Rollback

Pause writers and retain the database, archive files and import claims together. Deploy the previous application revision from a separate checkout. No storage migration is required. Do not delete or re-encode partitions, reassign their IDs, regenerate assessed prompts or backfill receipts from later prices. Keep mixed-field publication and CSV quick evidence disabled operationally on a rolled-back deployment until the fix is restored. Previously omitted metadata cannot be recovered from the affected Parquet bytes. Verify against original source material separately when needed.

## Local results

- Supplied regressions passed 8/8 Python and 4/4 Chromium. Extended CSV navigation and comparison passed 5/5. Focused backend groups passed 139 and 34. Full Python passed 1,607 with 3 existing conditional skips (two missing pinned T10 archive inputs and Windows lacking POSIX FIFO).
- Frontend passed 56 unit tests, TypeScript and production build. Browser counts were 252 main, 31 availability, 1 receipt, 3 playback, 2 bookmarks, 21 recorded-clock and 2 MT5-clock.
- Midnight passed 6/6 with the local MT5 Python bridge explicitly blocked in the subprocess, as in the offline browser harness. MetaQuotes-Demo recorded quote input 3da4e164a0a9 reproduced GBPUSD June 8 case 9943bf8fd1e2e68f4cf1 at cutoff 1780900560 after relocation. The historical run created zero trades. The qualifying linked plan and restart were synthetic. No orders or strategy changes.
- During development a malformed legacy test helper lacked the connection argument (four failures, exit 1). Passing connection=None restored the original defensive tests. The first recorded-clock run failed one case (exit 1) because a paper feed allowlist incorrectly blocked chart capture on the pinned utc-control feed. The starting checkout passed that case. Separating paper eligibility restored all 21 checks.
- One concurrent Python run failed test_shadow_boundary on a SQLite journal (exit 1). The starting revision passed in isolation. All 26 shadow-reader cases and the full isolated rerun passed without relaxing the backup check. The initial Midnight run timed out loading the relocated strategy (exit 1). Its trace included requests to local MT5 routes. External connection status was not established. The final isolated run blocked the bridge before starting the API. The earlier baseline had passed this journey in isolation.
- Warnings included Starlette TestClient/httpx deprecation, build chunk size and module directives, Node color variables and Windows Git line endings. No test retries, increased timeouts, workflow edits or hosted check requests.
