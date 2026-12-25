# Test Strategy

Verification runs offline against isolated temporary profiles with MT5 imports blocked (`sys.modules["MetaTrader5"] = None`) and no broker accounts, real orders, or real AI API keys.

## Test layers

- **Backend unit & integration (`pytest`):** Covers catalog migrations, concurrency, checksums, cutoff/origin/host policies, MT5 doubles, tick recording, replay, paper portfolios, forward testing/review, India cash research, security/vault hardening, and operations recovery.
- **Static checks & dependency audit:** `ruff`, `mypy`, and `pip_audit` run in CI on Linux (`checks.yml`).
- **PostgreSQL integration:** [`scripts/verify_postgres_migration.py`](../scripts/verify_postgres_migration.py) validates migrations and transaction semantics against a disposable PostgreSQL 16 cluster.
- **Frontend unit tests (`npm --prefix frontend test`):** Runs `node --test scripts/journal-controls.test.mjs` and Vitest (`vitest run`).
- **Browser end-to-end (Playwright Chromium):**
  - Default suite: [`frontend/playwright.config.ts`](../frontend/playwright.config.ts) (`npm --prefix frontend run e2e`, sharded as `browser-1/2`, `browser-2/2` on Linux and `browser-1/3`..`3/3` on Windows).
  - Consolidated secondary suites: [`frontend/playwright.suites.config.ts`](../frontend/playwright.suites.config.ts) with `--project=<name>` for the 7 CI-active secondary suites (`recording`, `availability`, `receipt`, `playback`, `bookmarks`, `recorded-clock`, `mt5-clock`) plus standalone `capacity` and `recorded`. See [PLAYWRIGHT_PROJECT_MAP.md](PLAYWRIGHT_PROJECT_MAP.md) for all 30 configs and CI migration commands.
  - Standalone Node Playwright checks: `npm --prefix frontend run test:health` ([`frontend/scripts/test-health.cjs`](../frontend/scripts/test-health.cjs)) and `npm --prefix frontend run test:venue-clock` ([`frontend/scripts/test-venue-clock.cjs`](../frontend/scripts/test-venue-clock.cjs)).
  - Source-backed & script-driven suites: `scripts/verify_saved_midnight_browser.py` (`midnight-fixtures` / private `midnight`) and `scripts/verify_paired_snapshot_restart.py` (private `paired`), plus T10/paper/reliability scripts documented in [PLAYWRIGHT_PROJECT_MAP.md](PLAYWRIGHT_PROJECT_MAP.md).

## Orchestration & CI workflows

- **Local targeted/full runner:** [`scripts/verify_changes.py`](../scripts/verify_changes.py) selects checks from changed paths against a baseline (`--base`), supports `--linux`, `--windows-public`, and `--full`, enforces lock consistency, allocates isolated port pairs, and checks JUnit skip policies. See [LOCAL_VERIFICATION.md](LOCAL_VERIFICATION.md).
- **GitHub Actions workflows:**
  - [`.github/workflows/checks.yml`](../.github/workflows/checks.yml) — Linux matrix (`backend`, `build-and-restart`, `browser-1`, `browser-2`, `recording`, `replay`) including `ruff`, `mypy`, `pip_audit`, PostgreSQL 16 verification, and offline launcher/backup restore checks.
  - [`.github/workflows/windows-public.yml`](../.github/workflows/windows-public.yml) — Windows public preview verification plus 6 backend shards, `recording`, 3 default browser shards, and `replay`.
  - [`.github/workflows/connected-build.yml`](../.github/workflows/connected-build.yml) — Isolated connected-markets preview packaging.
  - [`.github/workflows/market-load.yml`](../.github/workflows/market-load.yml) — Dense recording, forward soak, market integrity, and process-restart workloads.

Live provider entitlements, real broker feeds, and private source archives (`TRADEFORGE_T10_SOURCE_STORAGE`, `TRADEFORGE_COMPARISON_SOURCE_DIR`, `TRADEFORGE_MIDNIGHT_QUOTES`) are verified separately from public CI runs.
