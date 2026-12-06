# Saved strategy browser verification

The reviewed implementation at `cc9b43651ee0bb94365efee64f1ce92a3b1ebbb3` returned the correct quote and bar counts but rendered the same empty-state message on all three dates. Copying the original manifest to another path also changed its displayed label to “Synthetic fixture”. The [before record](before.json) contains each public API summary, run ID, manifest digest and the text Chromium actually rendered.

The corrected production implementation was `81cd4e7e6b57bd2109ca127482acf0802b294828`. The tests use fresh databases and the real MetaQuotes-Demo archive for the historical cases. The linked screenshots show sessions reopened from saved runs. The browser checked the same values immediately after each fresh run. [After readbacks](coverage-readbacks.json)

| Pair and NY session | Coverage | M3 / M15 bars | Quotes | First missing M3 bar |
|---|---|---:|---:|---|
| AUD/USD · Dec 1, 2025 | [Complete, zero candidates](coverage-complete.png) | 100 / 20 | 8,634 | — |
| AUD/USD · Dec 25, 2025 | [Zero available quotes](coverage-zero.png) | 0 / 0 | 0 | 00:00 NY · 10:30 IST |
| GBP/USD · Oct 27, 2026 | [Partial, with observed quotes](coverage-partial.png) | 5 / 1 | 12,473 | 00:15 NY · 09:45 IST |

Chromium inspected the real June 8 strict rejection, rewound to the previous candle and advanced again. The decision view excluded session-end coverage and the earlier candle hid the later rejection. The absent-calendar version still blocked, and the chart-baseline version reopened its own decision in Market Terminal. The historical strategy evaluations produced zero Trade Plans. [Version and write counts](historical-browser.json)

After a server restart, a byte-identical archive manifest at a second path reopened the same strict run. The browser exercised both the saved run and another evaluation on the same version. The API returned the same input pin, cutoff, candle series and complete decision evidence. [Relocated input readback](relocated-readback.json)

The strict planner acceptance used synthetic quotes. The operator edited the entry from 1.33040 to 1.33039. A repeated explicit save returned the same plan. A new API process and browser reopened the saved plan and exact decision. The screenshot shows the structural invalidation levels and protective stop alongside the saved operator prices. [Reopened plan](reopened-strict-plan.png) · [Restart readback](reopened-plan-readback.json) · [Fixture plan readback](fixture-browser.json)

An extra manifest property changed the input digest over the same synthetic quotes. The results, draft, saved plan and terminal used the unrecognized-input label. [Unrecognized-manifest readback](unrecognized-browser.json)

## Rerun

From the checkout root, use the locked Python and frontend dependencies and installed Playwright Chromium. The output directory must be fresh. Each project starts its own frontend and backend. The restart phases reuse their earlier project's database.

```powershell
python -m scripts.verify_saved_midnight_browser --data K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1 --out "$env:TEMP/tradeforge-pr61-browser-$([guid]::NewGuid())"
Push-Location frontend
npm.cmd test -- --maxWorkers=2
npm.cmd run build
Pop-Location
```

The six Chromium tests ran with zero retries. Vitest passed all 50 frontend tests, and the production build passed TypeScript and Vite.
