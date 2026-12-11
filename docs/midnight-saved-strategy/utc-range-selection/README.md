# UTC range selection and bounded Bar replay

Reviewed `2f13d3ca2eb9f40bebb3356a62f59802f8459ae8`. Product correction `a9ab07b91c602efbf066ab6b746c670d3fb36211`.

The tests run with isolated storage and controlled OHLC and receipt schedules. Winter uses EURUSD M1, December 9, on feed `mt5-34f7bdfcb4b6`. The interval entered is 10:20–10:31 UTC, which maps to 12:20–12:31 on the winter archive clock. The earlier partition copies the original bars two hours earlier with 50 added to each OHLC field. The summer control uses a three-hour shift; the Dukascopy control uses UTC coordinates.

| Operator action | Reviewed head | Corrected head |
| --- | --- | --- |
| Load and freeze 10:20–10:31 UTC with the intended partition alone | Both returned 404 | Load returns 200 and Freeze returns 201. First verified open is 10:20 at 16. |
| Repeat with the earlier partition present | HTTP success, but first verified open was 08:20 at 66. Plan and blind review used 08:31. | Same intended partition, all ten candles, last open 10:29. Snapshot, reopened plan, ZIP manifest and blind prompt use 10:31. |
| Request bounded native quick replay at 10:30:59 | 409 while unbounded quick and Freeze returned nine | All three return nine. At exactly 10:31 all three return ten. A wholly future interval supplies no candles. |

[Starting-head API reproductions](before.json) · [Corrected API responses](after.json) · [Corrected Chromium journeys](chromium.json). The API evidence includes the result of saving and declining a plan on the wrong earlier partition. The Chromium records include the actual requested URL and replay body, native coverage bounds, selected partition hash, plotted OHLC, displayed UTC cutoff, snapshot, reopened plan, manifest and blind prompt. The pre-receipt quick control displays the ninth candle's receipt at 10:29 while the simulated server clock is 10:30:59.

Run the public API regression from the repository root and the browser and frontend checks from frontend. Set TRADEFORGE_E2E_PYTHON to the project Python interpreter if it is outside the checkout. Each browser configuration uses a disposable database.

```powershell
python -m pytest -qs research_backend/tests/test_utc_range_selection.py research_backend/tests/test_same_day_replay.py research_backend/tests/test_native_replay_window.py research_backend/tests/test_blind_archive_availability.py research_backend/tests/test_workspace_tools.py
cd frontend
npm run build
npm test
npx playwright test --config playwright.availability.config.ts
npx playwright test --config playwright.receipt.config.ts
npx playwright test --config playwright.playback.config.ts
npx playwright test --config playwright.bookmarks.config.ts
npx playwright test --config playwright.recorded-clock.config.ts
```

For the before comparison run the corrected test_utc_range_selection.py against product files from the reviewed commit. The first four UTC selection cases and both capture boundaries emit UTC_RANGE and NATIVE_BOUND records.
