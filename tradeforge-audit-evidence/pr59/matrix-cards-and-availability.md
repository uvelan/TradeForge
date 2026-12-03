# PR #59 matrix mini charts and H1 availability

Playwright exercised the Evidence & SMT Matrix and the Trade plan builder using the raw M15 fixture in `frontend/e2e/fixtures/evidenceMatrixCandles.ts` and controlled H1 candles. Browser routes replaced market candles and symbol discovery. Plan creation and reopening used the real API and an isolated temporary SQLite archive. Each saved case checked the visible draft, browser local storage, the outgoing POST, the 201 response and an independent GET by the returned trade ID.

## M15 instrument cards

Each nonempty card was checked for its quote and move, the displayed UTC bar opening time and the numerical position/dimensions of each SVG candle body and wick. The fixture date was 2026-07-06.

| Changed coverage | EURUSD.r at reviewed head | EURUSD.r after repair | Other cards after repair |
| --- | --- | --- | --- |
| GBP 8 bars | 1.13124, +2.94%, 8 bars | 1.13124, +2.94%, 09:45 UTC, 8 bars | GBP 1.36120, +4.81%, 09:45, 8 bars. JPY 154.259, +2.94%, 09:45, 8 bars. |
| GBP 3 bars | 1.11662, +1.51%, 3 bars | 1.13124, +2.94%, 09:45 UTC, 8 bars | GBP 1.33959, +2.53%, 09:15, 3 bars. JPY geometry and quote matched GBP 8. |
| GBP 0 bars | 1.13124, +2.94%, 8 bars | 1.13124, +2.94%, 09:45 UTC, 8 bars | GBP empty. JPY geometry and quote matched GBP 8. |
| JPY 3 bars, then 0 | EUR and GBP 8 bars | EUR geometry and quote matched GBP 8 | GBP geometry and quote matched GBP 8. JPY 152.267, +1.42%, 09:15, 3 bars, then empty. |
| GBP lagged one bar | 1.12334, +2.22%, 7 bars | 1.13124, +2.94%, 09:45 UTC, 8 bars | GBP 1.34765, +3.77%, 09:30, 7 bars. JPY geometry and quote matched GBP 8. |

The reviewed head exposed no bar opening timestamp in any card. With the lagged GBP fixture, **Record Decision** used EUR 1.13124 at its 10:00 UTC close. **Commit to Trade Plan** used the 09:45 UTC matched closes, EUR 1.12334 and GBP 1.34765.

## H1 close availability

The closing bar opened at 10:00 UTC and nominally closed at 11:00 UTC. Both actions were exercised for each single-availability and multi-bar fixture.

| Fixture | Reviewed head | After repair |
| --- | --- | --- |
| Missing or modeled closing receipt | Unknown with 11:00 cutoff | Unknown with 11:00 cutoff |
| 10:30 receipt on 10:00-open bar | Saved a 10:30 recorded availability claim with 11:00 cutoff | Unknown with 11:00 cutoff |
| 11:00 receipt on 10:00-open bar | Recorded 11:00 with 11:00 cutoff | Recorded 11:00 with 11:00 cutoff |
| 11:02 receipt on 10:00-open bar | Recorded 11:02 with 11:02 cutoff | Recorded 11:02 with 11:02 cutoff |
| Mixed pair, EUR 10:30 and GBP 11:02 | Claimed both receipts with 11:02 cutoff | EUR unknown, GBP recorded at 11:02, cutoff 11:02 |
| Earlier 09:00 bar received at 11:05, last bar receipt 10:30 | 11:05 cutoff and invalid closing receipt claim | 11:05 cutoff with last-bar availability unknown |
| Earlier 09:00 bar received at 10:30, last bar receipt 10:30 | 11:00 cutoff and invalid closing receipt claim | 11:00 cutoff with last-bar availability unknown |

The 11:05 receipt shows that earlier bars can move the knowledge cutoff. The 10:30 receipt is valid for the 09:00 bar and invalid for the 10:00 bar. The latest nominal close sets the 11:00 cutoff floor, so the earlier 10:30 receipt cannot affect the saved cutoff. Evidence states availability for the final bar of each contributing instrument.

The repaired server also reopened an immutable baseline plan from the isolated archive. GET /research/api/trades/TD-0B46D1E64EEE returned HTTP 200 and preserved the originally recorded 10:30 wording and 11:00 knowledge cutoff.

## Commands

Run from `frontend`. Set `TRADEFORGE_E2E_PYTHON` to the project Python interpreter and `TRADEFORGE_E2E_API_PORT` and `TRADEFORGE_E2E_UI_PORT` to the loopback ports below. The Playwright configuration creates a unique local archive on startup.

- Reviewed `2c7e9d8cda77aab809f639e12e42f6b5e1b5fb48` plus the regression spec, API/UI ports 8857/4317. `npm run e2e -- evidence-matrix-pair-timing.spec.ts --output=./test-results/pr59-cards-red --grep 'M15 mini charts|H1 availability:' --reporter=line`
- Repaired workspace, API/UI ports 8858/4318. `npm run e2e -- evidence-matrix-pair-timing.spec.ts --output=./test-results/pr59-cards-green --reporter=line`

A concurrent visibility-only run shared Playwright's default output directory with a full run. The shared directory was reset during trace capture, which produced a harness-only missing-file error. The commands above use independent artifact directories.
The reviewed checkout had 8 expected failures and 8 passed (2.1m). The repaired workspace had 24 passed (2.4m).
