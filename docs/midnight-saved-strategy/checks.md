# Verification and assignments

The implementation began from an unshallow checkout. After fetching main, `git merge-base --is-ancestor 5a86d9be15feedcc7c87228ee84b9d76f03e227b origin/main` returned 0. The fetched tip was that exact PR #60 merge. Work ran in a separate checkout of `codex/midnight-saved-strategy`.

| Assignment | Verification performed |
|---|---|
| Standard implementation agent, saved backend | Schema-3 validation, legacy fingerprints, saved versions, run/authority binding, immutable results and cutoff API. Ran the saved and legacy validation suites. |
| Standard implementation agent, planner | Existing draft/save/revise/reopen path, AUDUSD migration, concurrent retries, generated strict fixture, and regression tests for creation and revision evidence. |
| Standard implementation agent, frontend | Builder and evaluation, Market Terminal, planner prefill and saved-plan navigation. Ran both explicit operator journeys in Chromium. Checked the return control at a 390 × 844 viewport. |
| Separate standard acceptance agent | Chromium reload/rewind/advance, legacy v1/v2, absent calendar, both currency gates and eight mismatched run/version/input/case links. [Readbacks](browser-cutoff-verification.json) |
| Coordinating agent | Verified base ancestry and archive, ran both standalone reference evaluations and all four saved-strategy population runs through HTTP, checked every source field and locator, ran planner restart probes, operator regressions and repository checks. Corrected the delayed-blocker locator. |
| Independent frontier reviewer, GPT-6.2-astra | Locked predictions from the protocol, raw input windows and synthetic quote generator before accessing outputs. Reproduced two defects in the first delivery and retested the fixes against implementation `adfe3d65fff6050a306284d0681110168d189b2d`. The reviewer recorded two differences from the blind predictions and explained each using cutoff evidence. [Lock](review-lock.md) · [Ship verdict](review.md) |

## Recorded outcomes

- Four fresh saved configurations each evaluated the 522 scheduled pair-sessions. Every reference case and session field matched, as did each case's new strategy/version/run/cutoff link. Fresh reference receipts matched the published approved and control receipts byte for byte. [Per-case results](parity/parity.json)
- The qualified fixture and real June 8 rejection passed through the API with two independent server processes each. Identical create requests produced one saved plan, the operator entry edit survived restart, and the pinned replay removed future levels when rewound. Historical rejection returned HTTP 409 on draft creation. [Fixture](fixture-owner.json) · [Historical](historical-owner.json)
- The two saved-strategy Chromium journeys passed at zero retries on the reviewed code. An earlier draft kept the Return control outside the narrow viewport. The final UI exposed both controls and failed closed on an inconsistent locator. [Fixture readback](browser/fixture-browser.json) · [Historical readback](browser/historical-browser.json)
- Seven real HTTP paper-occupancy scenarios passed. The two browser save and two restart/reopen scenarios passed. AUDUSD operator entry 0.71080 expired while the mechanical limit at 0.71124 filled. The separate nine-test Midnight Chromium suite passed at zero retries. [Shared paper slot](operator-http.json) · [Saved chart](operator-browser/4f242f7001569256d0fa-M3-final.png) · [Mechanical chart](operator-browser/4f242f7001569256d0fa-M3-comparison.png) · [Restart counts](operator-browser/review-writes.json)
- TypeScript and the production build passed. Vitest passed 50 tests in 12 files. The reviewer's two independent Python invocations passed 84 tests. The repository workflow runs the full Python and Chromium suites, build and Vitest on Windows. The PR records the final suite outcomes. [Repository CI](https://github.com/uvelan/TradeForge/pull/61/checks)

## Commands

First run the data and parity commands in the [owner walkthrough](README.md#replicate). These additional checks use the same Python environment, Node lockfile and installed Chromium as CI. The browser driver provisions separate temporary servers for historical and synthetic runs.

```powershell
$env:TRADEFORGE_T10_SOURCE_STORAGE = 'K:/Projects/TradeForge/storage'
$env:TRADEFORGE_MIDNIGHT_QUOTES = $q
& $py -m pytest -q -ra
& $py -m scripts.verify_saved_midnight_browser --data $q --out "$out/saved-browser"
Push-Location frontend
npm ci
npx playwright install chromium
npm run build
npm test
$env:TRADEFORGE_E2E_PYTHON = $py
$env:TRADEFORGE_E2E_API_PORT = '8624'
$env:TRADEFORGE_E2E_UI_PORT = '4624'
npm run e2e -- --retries=0 --output "$root/full-browser"
$env:TRADEFORGE_MIDNIGHT_QUOTES = $q
npm run e2e -- --config playwright.midnight.config.ts --retries=0 --output "$root/legacy-midnight"
Pop-Location
```

The two original quote files for the June examples and their warm-up partitions belong to the private local archive. Git contains the input manifest, hashes, frozen outputs, generated fixture source and verification evidence. A reproduction requires the manifest-matched archive to recompute historical results.
