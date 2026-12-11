# Quick replay decisions and blind playback arrivals

Reviewed head: `c2747b7f6fc5e07614b601e7b31071940a55af01`.
Product correction: `2373e041adfc9b7516aa8e86283d12fa3dfa36a9`.
Additional companion-free regression: `0d8118077c542c27e6a8c205b02cdf9e7b2f0c83`.

These are **controlled receipt schedules** over disposable saved MT5 fixture candles for December 9, 2026. Chromium drives the real local API and Vite app with isolated storage. These receipts do not establish actual broker arrival latency or live trading results. No broker orders are submitted.

## Quick Bar replay

[Before](quick-before.json) records the actual rejected snapshot request (409, native 12:31 paired with UTC 10:30) and the unattached plan/export incorrectly saved at 10:30. The attached baseline journey stops at the hard snapshot assertion.

[After](quick-after.json) records both complete app journeys, with and without a snapshot. Seek at 10:30 returns nine candles; seek at 10:31 returns ten. The replay control, Evidence decision, planner draft, trade POST, reopened v1 plan and downloaded ZIP manifest all use UTC 10:31. The actual chart snapshot request pairs native 1796819460 with UTC 1796812260, returns 201 and reads back UTC 10:31. The selected final candle bookmark still identifies its UTC 10:29 open (1796812140).

## Blind review

[Before](playback-before.json) contains observed initial/restart/boundary states from the failing journeys. Hard assertions stop navigation at the first mismatched plotted series; there is no claimed baseline capture of the later path.

[After](playback-after.json) contains three passing cases: ordinary tenth receipt with and without a companion, and equal ninth/tenth receipts with a companion. Each records initial load, Restart, every forward step, 10:28, 10:30, final 10:31, rewind, UTC seek, and final after rewind. Exact plotted timestamps for every lane are checked against the shared cutoff.

With ordinary tenth receipt, 10:28 has the first eight primary candles, 10:30 has those eight plus the tenth, and 10:31 has all ten in native open-time order. Equal receipts advance atomically. Initial and final-after-rewind clocks and plotted arrays agree. Every navigation state preserves the prompt hash and has zero review steps. The explicit assessment creates exactly one step and preserves the complete frozen prompt.

## Validation

From the repository root, run `python docs/midnight-saved-strategy/mt5-quick-blind-playback/verify.py` to check the checked-in evidence.

From `frontend`, use the project's Python environment in `TRADEFORGE_E2E_PYTHON` and distinct free API/UI ports in `TRADEFORGE_E2E_API_PORT` and `TRADEFORGE_E2E_UI_PORT`:

```powershell
npx playwright test --config playwright.availability.config.ts
npx playwright test --config playwright.playback.config.ts
npx playwright test --config playwright.recorded-clock.config.ts
npx playwright test --config playwright.bookmarks.config.ts
npm test
npm run build
```

Local results: 31 browser tests (5 availability, 3 arrival playback, 21 recorded-clock, 2 bookmarks), 56 frontend unit tests, TypeScript and production build passed. Affected backend regressions: 91 passed. The full backend and all browser configurations run in both hosted push and pull_request workflows, including ordinary MT5 clock controls.

Existing backend clock validation is unchanged, including rejection of inconsistent native/UTC pairs. Revision-level captures retain their existing semantics where individual arrivals are unknown. Missing-receipt fallback, unknown broker clock, delayed availability, sparse/recorded replay and selected-candle bookmark controls are retained. CI commands and existing assertions are retained; the new playback configuration is appended.
