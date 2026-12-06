# Calendar replay and saved-run history

These findings were reproduced on [`5d71dcd`](https://github.com/uvelan/TradeForge/commit/5d71dcd9c6bb19c04e53e7f89549a05e4126ddbd). The backend correction is [`51ae9ba`](https://github.com/uvelan/TradeForge/commit/51ae9ba5cb1b927601dd3c2d01dc66a08041f482). The corrected implementation including Strategy Builder is [`648913f`](https://github.com/uvelan/TradeForge/commit/648913fcd4093853547ca2332ed6347258af3b7a). [PR #61](https://github.com/uvelan/TradeForge/pull/61) identifies the final evidence head and its hosted checks.

| Finding | Before | After |
|---|---|---|
| An unrelated file disabled a saved replay | The original GBP/USD replay returned 200. Adding `00-unrelated.json` with schema 0 changed it to 409. | After restart with valid A renamed, default B, malformed JSON and unsupported-schema JSON present, the direct decision and fixture Trade Plan links returned their original response bytes. Removing or changing A returned a diagnostic 409. The absent control retained its null calendar digest. [Fixture and historical responses, hashes and commands](calendar.md) |
| Older sessions were unreachable in Strategy Builder | After creating 101 historical runs, the UI showed 50 and the largest list showed 100. Omitted run `3bdb27bff11bd1015a9241d1c26d7a90b92671b7f90103ae811fd48dd5515790` returned 200 by ID. | From the reloaded Strategy Builder, choose **Saved runs → Older runs** twice. Select the June 8 GBP/USD run, choose case `9943bf8fd1e2e68f4cf1`, then open it in Market Terminal at cutoff `1780900560`. The historical case rejected 18 reward points against 44 risk points. [Browser captures and readbacks](browser/README.md) |

## API contract and write checks

Existing requests to `GET /research/api/strategies/v1/{strategy_id}/midnight-runs?version=1` still return an array. Add `paged=true` to receive `items` and `next_cursor`. Page size defaults to 50 and is capped at 100. Pass the returned cursor with the same strategy and version. A null cursor marks the last page, including an exact page boundary. The endpoint orders by descending creation timestamp, then ascending run ID within ties. An unknown, malformed or cross-version cursor returns HTTP 422.

The public API regression covers empty history, exact and partial last pages, equal timestamps, a newer insert between reads, and scope isolation. The [population readback](population-pages.json) reconciles all 522 pre-existing IDs in each of four historical strategy versions. Each version took five pages of 100 and a final page of 22 with zero duplicates, missing or extra IDs. Browsing and replay preserved counts for strategy runs, trades, plan revisions, journal entries, operator decisions and paper events.

## Verification and reproduction

The calendar and browsing checks above are fresh targeted runs. The [earlier 7,576-case and 2,088-session historical parity report](https://github.com/uvelan/TradeForge/blob/5d71dcd9c6bb19c04e53e7f89549a05e4126ddbd/docs/midnight-saved-strategy/pr61-fixes/parity/parity.json) was generated against backend `d566c7384c02d7c3e5b05ab574dc63a6c96cfa6b`. The population check here reads those saved results. Historical inputs are the archived MetaQuotes-Demo quotes. The qualifying Trade Plan uses the separately registered synthetic manifest.

The [separate reviewer’s predictions](independent-lock.md) were committed at `8e9ce3c` before the fixes. See the [independent review](independent-review.md) for its observations, commands and scope.

The focused Python suite passed 39 tests, the six existing saved-strategy Chromium journeys passed, and all nine legacy Midnight Chromium tests passed. The frontend unit suite passed 50 tests. TypeScript and the production build passed. Exact historical and fixture replay commands are in the [calendar receipt](calendar.md) and browser instructions are in the [paging walkthrough](browser/README.md).

```powershell
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
$proof = 'docs/midnight-saved-strategy/pr61-fixes/calendar-history'
$prior = 'K:/Projects/TradeForge/storage/pr61-review-fixes-d566c73/research/tradeforge.sqlite3'
$env:TRADEFORGE_MIDNIGHT_QUOTES = $q
& $py -m pytest -q -ra -p no:cacheprovider research_backend/tests/test_midnight_calendar_archive.py research_backend/tests/test_midnight_calendar_wiring.py research_backend/tests/test_midnight_fvg.py research_backend/tests/test_midnight_operator_timeline.py research_backend/tests/test_midnight_pinned_sources.py research_backend/tests/test_midnight_strategy_plan.py research_backend/tests/test_midnight_plan_thesis_and_utf8.py research_backend/tests/test_saved_midnight_strategy.py research_backend/tests/test_midnight_run_history.py
& $py "$proof/check_population.py" --source $prior --quotes $q --reference docs/midnight-saved-strategy/pr61-fixes/parity --out "$env:TEMP/midnight-population-pages.json"
& $py -m scripts.verify_saved_midnight_browser --data $q --out (Join-Path $env:TEMP ('saved-midnight-' + [guid]::NewGuid()))
Push-Location frontend
$env:TRADEFORGE_E2E_PYTHON = $py
$env:TRADEFORGE_E2E_API_PORT = '8648'
$env:TRADEFORGE_E2E_UI_PORT = '4648'
npm.cmd run e2e -- --config playwright.midnight.config.ts --retries=0 --output (Join-Path $env:TEMP ('legacy-midnight-' + [guid]::NewGuid()))
Pop-Location
```

To regenerate the historical database elsewhere, use the [original public evaluation procedure](../README.md#reproduce) and pass its matching database and parity indexes to `check_population.py`. The checker copies the source SQLite database before opening it.
