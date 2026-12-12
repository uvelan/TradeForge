# Independent review · calendar replay and saved-run history

**Both fixes pass on `648913fcd4093853547ca2332ed6347258af3b7a`.** I am a separate AI reviewer. I locked my [expected outcomes](independent-lock.md) at `8e9ce3c725c229b4f4319586758a9774509ecc91` before inspecting implementation changes or results. I knew the scenarios, the earlier PR review and the published benchmarks. I used an extracted copy of `5d71dcd9c6bb19c04e53e7f89549a05e4126ddbd` for the before runs and separate temporary databases and local server processes for each reproduction. The [independent readbacks](independent-readbacks.json) contain the concrete case IDs, saved URLs, pins, response hashes, HTTP results, page counts and business-table counts.

## Saved calendar and restart

At the reviewed SHA, inserting a single `00-unrelated.json` containing `{"schema":0}` turned the fixture and historical direct replay from 200 to 409. With malformed JSON also present, the saved fixture plan link returned 409 after restart. On the corrected SHA:

- I renamed calendar A to `zz-renamed-calendar-a.json`, installed independently generated valid B as the default, and left unsupported-schema and malformed files ahead of A in filename order. The fixture direct URL and stored plan link both returned 200 after restarting the server. Each entire response matched its pre-rotation response, including all 44 M3 candles, case `46784a119dd5b99fd057`, cutoff 1780899120, input identity and gate evidence. The server continued to label the generated quotes as a fixture.
- Historical GBP/USD case `9943bf8fd1e2e68f4cf1` retained all 52 candles and identical gate evidence after restart. The decision at 1780900560 still rejected 18 points of reward over 44 points of risk. The original run-ID route also returned 200 with calendar A and the same rejection.
- Appending one byte to A made the matching digest unavailable during the same process, despite earlier successful reads. Removing A and restarting also returned a diagnostic 409 for both inputs. The explicit absent-calendar controls returned 200 and null calendar digests.

## Saved-run history

I seeded a known qualifying June 8 fixture through the public strategy API and added 100 distinct sessions to the same version. The reviewed Chromium UI listed 50 runs with zero paging controls. Its legacy endpoint listed at most 100, omitted the oldest ID, and returned 200 for that same ID by direct lookup.

On the corrected UI I reloaded Strategy Builder, opened the saved strategy and used **Older runs** twice. The three pages contained 50, 50 and 1 runs. Selecting the single oldest run restored GBP/USD, June 8 2026 and version 1. I selected `46784a119dd5b99fd057` and clicked **Open decision candle in Market Terminal**. The rendered M3 replay and URL agreed on cutoff 1780899120 and run `66f57699c7b7b6dbd3e701270e0d5f272f01e7ea58c3960b7a9e51d6aa0cf07c`. The browser made zero mutating requests. The database remained at 101 runs and zero trades, plan versions, journal entries, operator decisions or paper events.

A separate public API probe on backend SHA `51ae9ba5cb1b927601dd3c2d01dc66a08041f482` covered empty history and a 100-run exact boundary. I fixed the fixture process clock while inserting the first 101 runs and restored normal time before adding a newer run between page requests. The traversal returned precisely the original 101 IDs once each. Malformed, unknown and cross-strategy/version cursors returned 422. Across the entire 522 symbol/date population, six pages of 100, 100, 100, 100, 100 and 22 reconciled to the originally inserted ID set by SHA-256. This was a fixture-backed history retrieval test. It does not replace the prior historical parity run.

## Reproduction and scope

I used independent Python HTTP probes and a Node Playwright harness, with `scripts.verify_midnight_operator.server` and `scripts.verify_saved_midnight_browser.frontend_preview` as local process launchers. The cases, page sizes, input classifications and server responses are recorded in the receipt. The committed probes below exercise the same public interfaces from the checkout.

```powershell
K:/Projects/TradeForge/.venv/Scripts/python.exe -m pytest -q research_backend/tests/test_midnight_pinned_sources.py
K:/Projects/TradeForge/.venv/Scripts/python.exe -m pytest -q research_backend/tests/test_midnight_run_history.py research_backend/tests/test_midnight_calendar_archive.py
K:/Projects/TradeForge/.venv/Scripts/python.exe -m scripts.verify_midnight_run_history --data K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1 --out <fresh-output-directory>
```

I ran the first two commands independently. Nine tests passed with the existing Starlette TestClient deprecation warning. My Chromium run used the separate harness described above. Broader build, hosted CI and frozen population parity are covered by the delivery evidence. I found no disagreement with my locked predictions.
