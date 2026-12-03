# Evidence Matrix price precision

The reviewed commit `3a0d02d4ae5076339e1cf40ced16fa2ae8c19523` turned the six-decimal EURUSD.r close `1.123456` into `1.12346` in the matrix, both planner drafts, their save requests, and the records retrieved by ID. The repaired workspace preserves `1.123456` through both actions. The same Playwright suite returned 8 expected failures and 2 passes on the reviewed commit, and all 10 passed after repair.

| Aligned EUR/GBP window | Observed EUR close | Visible Entry, local draft, POST, response, and GET before | Visible Entry, local draft, POST, response, and GET after | Before / after plan IDs |
| --- | --- | --- | --- | --- |
| Record Decision | 1.123456 | 1.12346 | 1.123456 | `TD-9CE0FF903D2F` / `TD-1A80F9C4E363` |
| Commit to Trade Plan | 1.123456 | 1.12346 | 1.123456 | `TD-9DB60CADCE68` / `TD-4176C191AD98` |

Before repair, the cards showed EUR `1.12346`, GBP `1.25120`, and JPY `151.240`. After repair they showed the declared six, four, and two decimal places respectively, `1.123456`, `1.2512`, and `151.24`. Reference Close showed `1.123456`. Primary evidence named `EURUSD.r 1.123456`. Matched evidence named `EURUSD.r 1.123456, GBPUSD.r 1.2512`. Both actions used the aligned 09:10 UTC close and cutoff. Every save returned HTTP 201 and every independent readback returned HTTP 200.

The repaired checkout reopened both reviewed-head records, `TD-9CE0FF903D2F` and `TD-9DB60CADCE68`. Both GET requests returned HTTP 200 with the originally stored Entry `1.12346`.

Planner captures at the aligned close are available for both actions. [Record Decision before](matrix-price-before-record.png), [Record Decision after](matrix-price-after-record.png), [Commit to Trade Plan before](matrix-price-before-commit.png), [Commit to Trade Plan after](matrix-price-after-commit.png).

| Fixture | Repaired Record Decision Entry and cutoff | Repaired Commit to Trade Plan Entry and cutoff | Repaired display and evidence |
| --- | --- | --- | --- |
| GBP lags EUR by one M5 bar | `1.123457` at 09:15 UTC | `1.123456` at 09:10 UTC | The EUR card shows the newer close and Reference Close shows the matched close. Both values had rounded to `1.12346` before repair. |
| Conventional 5/5/3 digits | `1.12350` at 09:15 UTC | `1.12340` at 09:10 UTC | The GBP and JPY cards show `1.25120` and `151.240`. Both cases passed before and after repair. |
| Symbol discovery returns HTTP 503 | `1.123457` at 09:15 UTC | `1.123456` at 09:10 UTC | With valid candles and no symbol metadata, display and evidence use the observed values. |
| Broker declares five EUR digits for six-digit closes | `1.123457` at 09:15 UTC | `1.123456` at 09:10 UTC | The EUR card, Reference Close, and evidence show `1.12346` according to the declared precision. The Entry and persisted plans preserve the exact selected closes. |

The browser intercepted only symbol discovery and candle responses. Playwright started the standard offline browser harness with a separate temporary archive for each run. That harness uses the real trade API and disables the local MT5 terminal. The regression checked `execution_enabled: false` and used paper plan saves with a stop at `1.12200` and target at `1.12650`. [Before and after readback receipts](matrix-price-receipts.json) include the captured values and API statuses for all ten cases on both builds.

Run from `frontend` with `TRADEFORGE_E2E_PYTHON` set to the project Python executable and use separate loopback ports and artifact directories. The baseline used API/UI ports `8866`/`4326`. The repaired workspace used `8865`/`4325`.

```powershell
npm run e2e -- evidence-matrix-price-precision.spec.ts --output=./test-results/pr59-price-baseline-final --reporter=line
npm run e2e -- evidence-matrix-price-precision.spec.ts --output=./test-results/pr59-price-fixed --reporter=line
```
