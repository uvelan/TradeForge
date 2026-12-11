# Saved MT5 receipts and quick chart reviews

[Before](before.json) at `9e6060a` and [after](after.json) at `2f9cedd` record public HTTP responses and exact visible native timestamps. Market history and replay creation use the same simulated UTC clock and disposable storage. The winter and summer receipts are controlled. The pre-close receipt at native 12:29:15 is intentionally malformed.

| Case | Before | After |
| --- | --- | --- |
| Receipt 45 seconds before close | Quick 201 with ten candles, range 409 | Both 409, no session inserted. Legacy invalid sessions reject reopening and snapshot creation. |
| Same day at 10:30:59 and 10:31 UTC | MT5 quick 409, range 422 | Both return nine then ten candles, matching the UTC-native control. The terminal freezes the latest interval at 10:31. |
| Attached quick chart at nine or ten candles | Blind prompt had zero lanes | One primary lane with exactly the visible timestamps, OHLC and verified receipts. A fresh API process reopens the same hash. |

[Chromium evidence](chromium.json) links both saved plans to their snapshot, downloaded ZIP manifest, blind prompt and persisted assessment. The browser tests inspect the plotted candlestick series. Legacy recovery requires session pins and an identifiable selection. Previously assessed reviews use their stored prompt.

Run `python -m pytest -q -s research_backend/tests/test_same_day_replay.py` from the repository root. From frontend, use the project interpreter in TRADEFORGE_E2E_PYTHON:

```powershell
npm run build
npm test
npx playwright test --config playwright.receipt.config.ts
npx playwright test --config playwright.availability.config.ts
npx playwright test --config playwright.playback.config.ts
npx playwright test --config playwright.bookmarks.config.ts
npx playwright test --config playwright.recorded-clock.config.ts
```
