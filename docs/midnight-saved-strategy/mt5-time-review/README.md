# MT5 time handling

Tested [implementation 97f8b23](https://github.com/uvelan/TradeForge/commit/97f8b2385924b564fe6969dec0114e52c8842d5b) against [reviewed revision 2fecf9e](https://github.com/uvelan/TradeForge/commit/2fecf9ea89387b6cd7d704557212fb00baf1f310). The clock reproductions use controlled MT5 adapters, disposable databases and read-only endpoints. No broker orders or connected-terminal observations are part of this evidence.

| Operator check | Reviewed behavior | Corrected behavior |
| --- | --- | --- |
| Paired EUR/USD and GBP/USD M1 confirmation | Terminal and persisted monitor both showed 12:30Z on December 9. | Both show 10:30Z. The chart still plots the confirmation on the 12:29 broker candle. The confirmation became observable at the 10:30 close and the server recorded it four seconds later. Reload and repoll leave one alert with the same event key. [Browser and API fields](browser.json) |
| AUD/USD, December 9 at 05:15Z | The 07:10 broker point disappeared when the 07:00 open went offscreen. | Full and cropped windows draw 1.23450 at the same 07:10 point. Reference start is 07:00 broker time. The open was eligible at 05:01Z and the overlapping point at 05:11Z. Chromium inspects the plotted series after each request. [Point comparison](browser.json) |
| GBP/USD, Europe/Helsinki 03:30:00.123 | Both the October fold and March gap produced HTTP 200 and a fresh quote. | Both produce HTTP 503 with distinct reasons and no replacement quote. The live monitor refuses the same ticks. Ordinary quotes retain milliseconds and the inclusive −5 to +30 second freshness interval. [Raw quote responses](quotes.json) |

The API retains native `confirmed_at` and `confirmation_bar_time` for chart clients. Live responses expose `clock_domain`, `confirmed_at_utc` and `observed_at_utc`. Unknown or non-unique broker labels have no confirmed UTC instant. Historical live receipts are interpreted from saved feed provenance without rewriting them. Source-correction publication times already use UTC.

[Independent verdict and reproducible before/after inputs](independent/README.md). The reviewer independently checked the three defects and compared the same historical archive replay before and after.

## Verification

Before editing the implementation, the new public-route regressions produced 9 failures and 2 passes. Both Chromium journeys failed. On the implementation commit the focused backend group passed 171 tests and the additional quote, live-monitor and historical availability group passed 30. Chromium passed both clock journeys, TypeScript and the production build passed, and Vitest passed 53 tests.

The calendar regressions exercised both a fixture and the historical GBP/USD decision. The saved-run browser control opened all 101 runs across pages of 50, 50 and 1 and reopened the original June 8 decision. An initial run timed out during page reload. Both original tests passed in 10.6 seconds on the implementation checkout, with their 90-second timeouts, assertions and zero-retry setting unchanged. [Calendar and pagination receipts](controls.json)

Run from the repository root in PowerShell, with an installed Python environment and Chromium. The exact focused test list and local port selection are included below. Both browser servers use temporary storage. Standard GitHub Actions run the whole backend, frontend build, unit tests and browser suite, followed by the two clock journeys. The PR links the runs for the final delivery commit.

```powershell
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
& $py -m pytest -q research_backend/tests/test_mt5_time_domains.py --tb=short
& $py -m pytest -q research_backend/tests/test_bounded_crt_smt_successors.py research_backend/tests/test_indicator_engine.py research_backend/tests/test_midnight_calendar_archive.py research_backend/tests/test_midnight_calendar_wiring.py research_backend/tests/test_midnight_run_history.py research_backend/tests/test_mt5_stream.py research_backend/tests/test_mt5_time_domains.py research_backend/tests/test_smt_authority.py research_backend/tests/test_smt_causal.py research_backend/tests/test_smt_integrity.py research_backend/tests/test_smt_monitor_lease.py research_backend/tests/test_smt_watch_recovery.py research_backend/tests/test_smt.py
& $py -m pytest -q research_backend/tests/test_market_contracts.py research_backend/tests/test_midnight_live.py research_backend/tests/test_arrival_baseline.py research_backend/tests/test_arrival_integrity.py
& $py -m pytest -q

$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
$out = Join-Path $env:TEMP ('mt5-clock-' + [guid]::NewGuid())
mkdir $out
foreach ($kind in 'fixture','historical') {
    & $py -m scripts.verify_midnight_calendar_noise --repo . --dataset $kind --quotes $q --expect after --out "$out/$kind.json"
}
& $py -m scripts.verify_midnight_run_history --data $q --out "$out/history"

function FreePort {
    $s = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
    $s.Start()
    $port = $s.LocalEndpoint.Port
    $s.Stop()
    return $port
}
$env:TRADEFORGE_E2E_API_PORT = [string](FreePort)
$env:TRADEFORGE_E2E_UI_PORT = [string](FreePort)
$env:TRADEFORGE_E2E_PYTHON = $py
cd frontend
npm run build
npm test
node node_modules/@playwright/test/cli.js test --config playwright.mt5-clock.config.ts --reporter=list
```
