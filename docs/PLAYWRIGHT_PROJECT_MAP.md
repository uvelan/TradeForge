# Playwright Project Map

All 30 `frontend/playwright*.config.ts` files are **retained untouched** pending owner approval for removing any orphan or superseded configs.

- **Default suite:** [`frontend/playwright.config.ts`](../frontend/playwright.config.ts) remains the default configuration (`npm --prefix frontend run e2e`) and continues exporting `browserConfig(app, testStorage, bundled)`.
- **Consolidated secondary suites:** [`frontend/playwright.suites.config.ts`](../frontend/playwright.suites.config.ts) consolidates all 7 CI-active secondary suites plus 2 standalone non-env-guarded suites (`capacity`, `recorded`) into named Playwright `projects`. Because Playwright configures `webServer` at top level, run one server group per command (or use `--list` to inspect all 9 projects).

## Server groups in `playwright.suites.config.ts`

| Backend `app` | Frontend mode | Projects that can share one run |
|---|---|---|
| `research_backend.tests.recording_browser_app:app` | Vite dev (`e2e/vite.config.ts`) | `recording` |
| `research_backend.tests.smt_recorded_browser_app:app` | Bundled preview (`node e2e/preview.mjs`) | `availability` |
| `research_backend.tests.smt_recorded_browser_app:app` | Vite dev (`e2e/vite.config.ts`) | `receipt`, `playback`, `bookmarks`, `recorded-clock` |
| `research_backend.tests.mt5_clock_browser_app:app` | Vite dev (`e2e/vite.config.ts`) | `mt5-clock` |
| `research_backend.tests.recorded_browser_app:app` | Vite dev (`e2e/vite.config.ts`) | `capacity`, `recorded` |

## Complete inventory of `frontend/playwright*.config.ts` (30 files)

| File | `testDir` / `testMatch` | Backend / Server | Purpose & Env Requirements | Classification |
|---|---|---|---|---|
| `playwright.config.ts` | `./e2e` | `evaluator_browser_app:app` (Vite) | Default browser suite (`npm run e2e`, CI `browser-*` shards) and shared `browserConfig` factory | **Default (active)** |
| `playwright.recording.config.ts` | `./recording-e2e` | `recording_browser_app:app` (Vite) | CI `recording` suite: tick recording, replay, watch alerts | **Mapped** → `--project=recording` |
| `playwright.availability.config.ts` | `./availability-e2e` | `smt_recorded_browser_app:app` (bundled `e2e/preview.mjs`) | CI `availability` suite: bundled preview navigation & chart probe | **Mapped** → `--project=availability` |
| `playwright.receipt.config.ts` | `./receipt-e2e` | `smt_recorded_browser_app:app` (Vite) | CI `receipt` suite: SMT receipt verification | **Mapped** → `--project=receipt` |
| `playwright.playback.config.ts` | `./playback-e2e` | `smt_recorded_browser_app:app` (Vite) | CI `playback` suite: recorded playback controls | **Mapped** → `--project=playback` |
| `playwright.bookmarks.config.ts` | `./bookmark-e2e` | `smt_recorded_browser_app:app` (Vite) | CI `bookmarks` suite: chart bookmarks | **Mapped** → `--project=bookmarks` |
| `playwright.recorded-clock.config.ts` | `./recorded-clock-e2e` | `smt_recorded_browser_app:app` (Vite) | CI `recorded-clock` suite: recorded clock handling | **Mapped** → `--project=recorded-clock` |
| `playwright.mt5-clock.config.ts` | `./mt5-clock-e2e` | `mt5_clock_browser_app:app` (Vite) | CI `mt5-clock` suite: MT5 clock handling | **Mapped** → `--project=mt5-clock` |
| `playwright.capacity.config.ts` | `./capacity-e2e` | `recorded_browser_app:app` (Vite) | Standalone capacity suite (`1536×900`, `trace/video: off`) | **Mapped** → `--project=capacity` |
| `playwright.recorded.config.ts` | `./recorded-e2e` | `recorded_browser_app:app` (Vite) | Standalone recorded replay suite (`serviceWorkers: block`) | **Mapped** → `--project=recorded` |
| `playwright.saved-midnight.config.ts` | `./saved-midnight-e2e` (6 internal projects: `historical`, `fixture`, `history`, `relocated`, `unrecognized`, `reopen`) | External pre-started servers (`MIDNIGHT_BROWSER_URL`, `MIDNIGHT_FIXTURE_BROWSER_URL`) | Driven by [`scripts/verify_saved_midnight_browser.py`](../scripts/verify_saved_midnight_browser.py) (`midnight` / `midnight-fixtures`) | **Retained (script-active, multi-project)** |
| `playwright.comparison.config.ts` | `./comparison-e2e` (env-selected `testMatch`) | `comparison_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_paired_snapshot_restart.py`](../scripts/verify_paired_snapshot_restart.py) (`paired` job) | **Retained (script-active)** |
| `playwright.paper.config.ts` | `./paper-e2e` (env-selected `testMatch`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_PAPER_STORAGE`, `TRADEFORGE_PAPER_PHASE` | Driven by [`scripts/verify_plan_paper.py`](../scripts/verify_plan_paper.py) | **Retained (script-active)** |
| `playwright.reliability.config.ts` | `./comparison-e2e` (env-selected `testMatch`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE`, `TRADEFORGE_DRILL_PHASE` | Driven by [`scripts/verify_local_market_workspace.py`](../scripts/verify_local_market_workspace.py) | **Retained (script-active)** |
| `playwright.t10-confluence.config.ts` | `./comparison-e2e` (`**/t10-confluence.spec.ts`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE`, `TRADEFORGE_T10_CONFLUENCE_OUTPUT`, `TRADEFORGE_T10_CONFLUENCE_PHASE` | Driven by [`scripts/verify_t10_confluence_browser.py`](../scripts/verify_t10_confluence_browser.py) | **Retained (script-active)** |
| `playwright.t10-crt.config.ts` | `./comparison-e2e` (`**/t10-crt.spec.ts`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_crt_browser.py`](../scripts/verify_t10_crt_browser.py) | **Retained (script-active)** |
| `playwright.t10-h1-clock.config.ts` | `./comparison-e2e` (`**/t10-h1-clock.spec.ts`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_H1_CLOCK_STORAGE` | Driven by [`scripts/verify_t10_h1_clock.py`](../scripts/verify_t10_h1_clock.py) | **Retained (script-active)** |
| `playwright.t10-structure-liquidity.config.ts` | `./comparison-e2e` (`**/t10-structure-liquidity.spec.ts`) | `comparison_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_chart.py`](../scripts/verify_t10_chart.py) `--structure-liquidity` | **Retained (script-active)** |
| `playwright.t10-zone-gaps.config.ts` | `./comparison-e2e` (`**/t10-zone-gaps.spec.ts`) | `recorded_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_zone_gap_browser.py`](../scripts/verify_t10_zone_gap_browser.py) | **Retained (script-active)** |
| `playwright.t10-zones.config.ts` | `./comparison-e2e` (`**/t10-zones*.spec.ts`) | `comparison_browser_app:app` (Vite), `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_chart.py`](../scripts/verify_t10_chart.py) `--zones` | **Retained (script-active)** |
| `playwright.drawing-capacity.config.ts` | `./drawing-capacity` | Spreads `playwright.native-capacity.config.ts` (`TRADEFORGE_NATIVE_STORAGE`) | Native drawing capacity drill; not referenced by CI or `verify_changes.py` | **Orphan candidate (retained)** |
| `playwright.midnight.config.ts` | `./midnight-evidence` (`*.spec.ts`) | `tradeforge.api:app` (Vite) | Legacy Midnight config; superseded by `playwright.saved-midnight.config.ts` | **Orphan candidate (retained)** |
| `playwright.midnight-remote.config.ts` | `./midnight-evidence` (`manual`, `calendar.capture`, `calendar`, `references`, `study`) | External `MIDNIGHT_BROWSER_URL` | Driven by [`scripts/verify_midnight_manual.py`](../scripts/verify_midnight_manual.py) | **Retained (script-active)** |
| `playwright.native-capacity.config.ts` | `./native-capacity` | `recorded_browser_app:app` (Vite), `TRADEFORGE_NATIVE_STORAGE` | Native capacity drill; requires pre-prepared storage | **Orphan candidate (retained)** |
| `playwright.native-drawing.config.ts` | `./native-drawing-e2e` | `recorded_browser_app:app` (Vite), `TRADEFORGE_NATIVE_STORAGE` | Native drawing drill; requires pre-prepared storage | **Orphan candidate (retained)** |
| `playwright.smt-pin.config.ts` | `./comparison-e2e` (`**/smt-pin.spec.ts`) | `smt_pin_browser_app:app` (Vite), optional `TRADEFORGE_PAIR_STORAGE` / `TRADEFORGE_SMT_PIN_RESULTS` | Manual SMT pin verification; not in CI or `verify_changes.py` | **Orphan candidate (retained)** |
| `playwright.statement-upgrade.config.ts` | `./statement-e2e` | `evaluator_browser_app:app` (Vite) + runs `statement_v1_probe.py` at load time via Windows `.venv\Scripts\python.exe` | One-off statement v1 upgrade probe (Windows-only path) | **Orphan candidate (retained)** |
| `playwright.t10-common-timing.config.ts` | `./comparison-e2e` (`**/t10-replay-common-timing.spec.ts`) | Extends `playwright.comparison.config.ts` | Manual T10 common-timing check; not in CI | **Orphan candidate (retained)** |
| `playwright.t10-h1.config.ts` | `./comparison-e2e` (`**/t10-h1-replay.spec.ts`) | `comparison_browser_app:app` (Vite), optional `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_chart.py`](../scripts/verify_t10_chart.py) (line 81) | **Retained (script-active)** |
| `playwright.t10-indicators.config.ts` | `./comparison-e2e` (`**/t10-indicators-checkpoint.spec.ts`) | `comparison_browser_app:app` (Vite), optional `TRADEFORGE_PAIR_STORAGE` | Driven by [`scripts/verify_t10_chart.py`](../scripts/verify_t10_chart.py) (line 79) | **Retained (script-active)** |

## Standalone Node Playwright verification scripts (outside `playwright*.config.ts`)

| npm script | File | Purpose |
|---|---|---|
| `npm --prefix frontend run test:health` | [`frontend/scripts/test-health.cjs`](../frontend/scripts/test-health.cjs) | Loopback service-health dashboard desktop (1440px) and mobile (390px) verification |
| `npm --prefix frontend run test:venue-clock` | [`frontend/scripts/test-venue-clock.cjs`](../frontend/scripts/test-venue-clock.cjs) | Offline venue session transition verification across browser reopen |

## CI migration mapping (`.github/workflows/checks.yml`, `windows-public.yml`, `scripts/verify_changes.py`)

CI workflows and `scripts/verify_changes.py` were **not** modified in this commit. When ready to switch CI callers over to the consolidated config, apply these exact replacements (keeping `--workers=1 --retries=0 --reporter=list,junit --output=...` unchanged):

| Job | Current invocation | Consolidated invocation |
|---|---|---|
| `default` / `browser-*` | `npx playwright test --shard=...` | Unchanged (uses default `playwright.config.ts`) |
| `recording` | `--config playwright.recording.config.ts` | `--config playwright.suites.config.ts --project=recording` |
| `availability` | `--config playwright.availability.config.ts` | `--config playwright.suites.config.ts --project=availability` |
| `receipt` | `--config playwright.receipt.config.ts` | `--config playwright.suites.config.ts --project=receipt` |
| `playback` | `--config playwright.playback.config.ts` | `--config playwright.suites.config.ts --project=playback` |
| `bookmarks` | `--config playwright.bookmarks.config.ts` | `--config playwright.suites.config.ts --project=bookmarks` |
| `recorded-clock` | `--config playwright.recorded-clock.config.ts` | `--config playwright.suites.config.ts --project=recorded-clock` |
| `mt5-clock` | `--config playwright.mt5-clock.config.ts` | `--config playwright.suites.config.ts --project=mt5-clock` |

Equivalent npm scripts added to [`frontend/package.json`](../frontend/package.json): `e2e:suites:list`, `e2e:recording`, `e2e:availability`, `e2e:receipt`, `e2e:playback`, `e2e:bookmarks`, `e2e:recorded-clock`, `e2e:mt5-clock`.

Note: `scripts/verify_changes.py` unsets `PLAYWRIGHT_JUNIT_INCLUDE_PROJECT_IN_TEST_NAME`, preserving existing JUnit test identities. After CI migrates and the owner approves cleanup, the 7 superseded CI-active files and 2 standalone mapped files can be removed in a follow-up PR; orphan candidates should be audited individually before deletion.
