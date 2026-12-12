# Recorded MT5 evidence and decision cutoffs

The [failing regressions](https://github.com/uvelan/TradeForge/commit/15ab424) run against the [reviewed implementation](https://github.com/uvelan/TradeForge/commit/c750fc6365e0cc61999cbc70482a32941d8f561a). The [correction](https://github.com/uvelan/TradeForge/commit/c1a4119ca3876d99d99ef144207284b44185846a) preserves the [original ten-bar EUR/USD and GBP/USD receipt](../mt5-time-review/independent/tradeforge-independent-legacy-61.json). All December 9 clock comparisons below use a controlled fixture. The paper fills used imported fixture BI5 data in disposable databases. No terminal or brokerage orders were used.

| Operator check | Reviewed behavior | Corrected behavior |
| --- | --- | --- |
| Market search and knowledge as of a time | At 10:30:01Z the query included a confirmation recorded eight seconds later. The early package and paper action each wrote a row. | Market search finds the 10:30:00Z close. As-of search hides that revision through 10:30:08Z and admits it at 10:30:09Z. A previously observed candidate remains available. The early export returns 422, the early paper action returns 409, and neither writes. At equality both pass with otherwise qualifying data. [Public route receipts](independent/after.json) |
| Linked snapshot | A valid 10:31:00Z PNG returned 409. | The early request still returns 409 without a write. The 10:31:00Z request saves and reopens without an unavailable-evidence warning. Existing PNGs and metadata remain checksum-verifiable. Legacy cutoffs with an undocumented clock are labeled unverified. |
| Recorded replay | At the confirmation candle the banner displayed 12:29Z and 12:30Z. | At the same native index 9, Chromium displays the 10:29Z open, the 10:30Z market close and the 10:30:09Z revision receipt. Index 1, a non-pivot candle, and its bookmark survive reload. [Winter](independent/after.json) · [Summer](independent/after-summer.json) · [Undocumented broker](independent/after-unknown.json) · [UTC archive](independent/after-archive.json) |
| Decision review without a snapshot | The review returned 409 while looking for an archive partition on a live feed. | The review reads the two original checksum-verified captures at the eligible cutoff and preserves the assessed prompt across restart. Before observation it exposes neither the lanes nor the revision. Paper, package and review cutoffs share the same revision-level admission rule. |

The native event key remains `f1487505691371573a4dc931cc04a5fe1f184c3585974202e3c116650ae50108`. The recorded session remains `5b73abaf8fc8337930cceac2c4449fa066ab5c48cd5de7bd9f7d42931d5`. Replay clock metadata is projected after stored bytes have passed checksum verification. `confirmed_at_utc` identifies market confirmation. The existing live SMT `available_at` remains its nominal close for API compatibility. **Use `knowledge_available_at_utc` for a decision cutoff.** A trusted observation or publication must belong to the selected revision. The capture proves the candle arrays were available with that revision. It does not attest to a separate arrival time for every bar.

## Checks

The initial regression run produced 11 failures and three passes. The corrected cutoff suite passes all 17 cases, including additional correction, missing-proof and legacy snapshot cases. The affected backend group passed 65 tests before the last three regression cases were added. Three dedicated recorded-evidence Chromium journeys and all eight existing research journeys passed. The previous terminal/monitor and midnight-window browser controls passed. The earlier independent clock verification script still passes. All 53 frontend unit tests, TypeScript and the production build passed.

The calendar replay check used both the controlled fixture and the manifest-matched local historical quote archive. The saved-run browser traversed 50, 50 and 1 rows, reopened GBP/USD case `9943bf8fd1e2e68f4cf1` at cutoff `1780900560`, and issued no write requests. [Control results](controls.json)

From the repository root on Windows:

```powershell
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
& $py -m pytest -q -s research_backend/tests/test_mt5_recorded_cutoff.py --tb=short
& $py -m pytest -q -s research_backend/tests/test_mt5_recorded_cutoff.py research_backend/tests/test_mt5_time_domains.py research_backend/tests/test_decision_reviews.py research_backend/tests/test_plan_paper.py research_backend/tests/test_smt_authority.py research_backend/tests/test_chart_snapshot_lanes.py research_backend/tests/test_midnight_run_history.py research_backend/tests/test_midnight_calendar_archive.py
& $py docs/midnight-saved-strategy/mt5-time-review/independent/verify.py
$env:TRADEFORGE_T10_SOURCE_STORAGE = 'K:/Projects/TradeForge/storage'
& $py -m pytest -q -ra

$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
$out = Join-Path $env:TEMP ('cutoff61-' + [guid]::NewGuid())
mkdir $out
foreach ($kind in 'historical','fixture') {
    & $py -m scripts.verify_midnight_calendar_noise --repo . --dataset $kind --quotes $q --expect after --out "$out/$kind.json"
}
& $py -m scripts.verify_midnight_run_history --data $q --out "$out/history"

cd frontend
$env:TRADEFORGE_E2E_PYTHON = $py
# Set TRADEFORGE_E2E_API_PORT and TRADEFORGE_E2E_UI_PORT to two unused local ports.
npm run build
npm test
node node_modules/@playwright/test/cli.js test e2e/research.spec.ts --reporter=list
node node_modules/@playwright/test/cli.js test --config playwright.mt5-clock.config.ts --reporter=list
node node_modules/@playwright/test/cli.js test --config playwright.recorded-clock.config.ts --reporter=list
```

The [independent review and receipt verifier](independent/README.md) passed all four journeys. The [independent expectation lock](independent/expectations.md) precedes the implementation. The PR body links the two hosted checks for the final push. The [December 9 after-hours terminal receipt](https://github.com/uvelan/TradeForge/blob/95cb403d8e7587cf5016c65d8e7b9b14da0a6d16/docs/midnight-saved-strategy/live-mt5/README.md) belongs to the earlier live-strategy implementation.
