# Implementation Status

TradeForge is a local research and paper-trading workbench for Forex and Indian cash equities (NSE/BSE). Real-money broker execution and offsite basket handoffs are disabled.

## Current baseline & recent hardening

- **Workspaces & markets:** Dual **Forex** and **India** workspaces with multi-pane charts, saved strategies, Dukascopy/MT5/Upstox/Kite/Yahoo data integrations (read-only / practice only), company history, screener, and walk-forward research. See [MARKET_WORKSPACES.md](MARKET_WORKSPACES.md), [CONNECTED_MARKETS.md](CONNECTED_MARKETS.md), [FOREX_RELEASE.md](FOREX_RELEASE.md), and [INDIA_RELEASE.md](INDIA_RELEASE.md).
- **Recording, replay & paper execution:** Background MT5/tick recording engine, signal monitor, archive replay, Forex Lab, historical & forward paper trading, forward review, learning coach, broker simulator, activity inbox, schedule ownership, opt-in Windows supervisor, and independent health dashboard. See [MARKET_DATA_ENGINE.md](MARKET_DATA_ENGINE.md), [FORWARD_TESTING.md](FORWARD_TESTING.md), [FORWARD_REVIEW.md](FORWARD_REVIEW.md), [OPERATIONS.md](OPERATIONS.md), and [SUPERVISOR.md](SUPERVISOR.md).
- **Security & credential hardening (Waves 1–2):**
  - Exclusive `TRADEFORGE_OPENAI_API_KEY` requirement (no fallback to `OPENAI_API_KEY`); see [CREDENTIAL_MIGRATION.md](CREDENTIAL_MIGRATION.md) and [CONNECTED_MARKETS.md](CONNECTED_MARKETS.md).
  - Windows DPAPI vault hardening (`kite_store.py`, `tradeforge/postgres.py`) with regular-file, link-count, identity, and byte-limit validation plus native buffer zeroing.
  - Strict `OriginPolicyMiddleware` in [`tradeforge/api.py`](../tradeforge/api.py) rejecting duplicate, malformed, or untrusted `Origin` headers.
  - Hardened local panel file reads (`O_NOFOLLOW`, `nlink === 1`, 2 MiB limit, containment check) in [`frontend/vite.config.ts`](../frontend/vite.config.ts).
- **Playwright consolidation & docs refresh (Wave 3-A):**
  - Added [`frontend/playwright.suites.config.ts`](../frontend/playwright.suites.config.ts) consolidating the 7 CI-active secondary suites plus `capacity` and `recorded` into named projects, alongside matching `e2e:*` npm scripts in [`frontend/package.json`](../frontend/package.json).
  - Added [PLAYWRIGHT_PROJECT_MAP.md](PLAYWRIGHT_PROJECT_MAP.md) cataloging all 30 retained `frontend/playwright*.config.ts` files (mapped vs script-active vs orphan candidates pending owner approval for removal) and exact CI migration flags.
  - Refreshed [ARCHITECTURE.md](ARCHITECTURE.md), [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), [TEST_STRATEGY.md](TEST_STRATEGY.md), and `README.md`.

## Verification & CI coverage

- Offline CI workflows cover Linux ([`checks.yml`](../.github/workflows/checks.yml)), Windows public verification ([`windows-public.yml`](../.github/workflows/windows-public.yml)), preview packaging ([`connected-build.yml`](../.github/workflows/connected-build.yml)), and load/soak workloads ([`market-load.yml`](../.github/workflows/market-load.yml)).
- See [TEST_STRATEGY.md](TEST_STRATEGY.md) and [LOCAL_VERIFICATION.md](LOCAL_VERIFICATION.md) for local verification commands. Note: `W3-A` performed file edits only; the coordinator runs verification on this revision before merging.

## Open items & known limits

- **CI migration & orphan Playwright cleanup:** Update `scripts/verify_changes.py`, `checks.yml`, and `windows-public.yml` to invoke `playwright.suites.config.ts --project=<suite>`, then remove superseded/orphan `playwright*.config.ts` files only after owner review and approval.
- **Private source-backed acceptance:** T10 numerical checks, paired snapshot restart, and original Midnight historical recordings require external read-only archives (`TRADEFORGE_T10_SOURCE_STORAGE`, `TRADEFORGE_COMPARISON_SOURCE_DIR`, `TRADEFORGE_MIDNIGHT_QUOTES`).
- **Live provider & operational validation:** Broker entitlements (Kite, Upstox, MT5 demo), full market-day recordings, multi-week forward paper comparison, and off-device restore drills remain separate from offline CI.
- **F&O / real-money execution:** Explicitly out of scope; execution remains research/paper only.
