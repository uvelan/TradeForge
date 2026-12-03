# Evidence Matrix saved close precision

On reviewed commit `60b71f9f3f54501c0f4e9d729bfa2b30d9fa1a9f`, the corrected regression passed eight cases and failed both actions for the inconsistent broker fixture. The repaired code passed all ten cases. The fixture advertises five EURUSD.r digits and four GBPUSD.r digits. The EUR card and Reference Close both display `1.12346`, and the GBP card displays `1.2512`. The Entry and cutoff below were identical in both runs.

| Action | Entry | UTC cutoff on July 6, 2026 | Reviewed evidence prices | Repaired evidence prices | Reviewed / repaired paper trade IDs |
| --- | --- | --- | --- | --- | --- |
| Record Decision | `1.123457` | 09:15 | EURUSD.r `1.12346` | EURUSD.r `1.123457` | `TD-D7AD28C00021` / `TD-CFFD548F3EFA` |
| Commit to Trade Plan | `1.123456` | 09:10 | EURUSD.r `1.12346`, GBPUSD.r `1.2512` | EURUSD.r `1.123456`, GBPUSD.r `1.251234` | `TD-685E12258717` / `TD-ED8A688C0D6E` |

The test measured the evidence in the visible planner, local draft, POST body, returned plan, and independent GET by trade ID. Each run created ten paper plans. Every POST returned HTTP 201 and every GET returned HTTP 200. The conventional broker fixture retained padding such as EURUSD `1.12340` and GBPUSD `1.25120` in matched evidence. With the reviewed archive loaded on the repaired checkout, GET returned HTTP 200 for both reviewed IDs with their original Entry and evidence.

Playwright used the default offline paper API and a fresh temporary store per run. The test verified that execution was disabled. [Price precision regression](../../frontend/e2e/evidence-matrix-price-precision.spec.ts), [pair timing regression](../../frontend/e2e/evidence-matrix-pair-timing.spec.ts), [matrix scope regression](../../frontend/e2e/evidence-matrix-scope.spec.ts).

All 27 related browser tests and all 50 frontend unit tests passed. The production build passed with chunk size and dependency directive warnings.

Run these commands from `frontend`.

```powershell
$env:TRADEFORGE_E2E_API_PORT='18251'
$env:TRADEFORGE_E2E_UI_PORT='14251'
npm run e2e -- --output test-results/pr59-precision-reviewed-18251 e2e/evidence-matrix-price-precision.spec.ts

$env:TRADEFORGE_E2E_API_PORT='18252'
$env:TRADEFORGE_E2E_UI_PORT='14252'
npm run e2e -- --output test-results/pr59-precision-repaired-18252 e2e/evidence-matrix-price-precision.spec.ts

$env:TRADEFORGE_E2E_API_PORT='18253'
$env:TRADEFORGE_E2E_UI_PORT='14253'
npm run e2e -- --output test-results/pr59-matrix-related-18253 e2e/evidence-matrix-pair-timing.spec.ts e2e/evidence-matrix-scope.spec.ts

npm test
npm run build
```
