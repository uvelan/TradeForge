# PR #59 matrix regression evidence

## Pair rows

The reviewed baseline was `84653bbf169c5b62a6e7fef94371d6c5ca5ffacb`. The PR discussion returned no raw candle fixture. The substitute fixture in `frontend/e2e/fixtures/evidenceMatrixCandles.ts` fixes eight M15 closes and their UTC timestamps for each of EURUSD, GBPUSD and USDJPY. The browser test derives expected values directly from the input. It intersects exact timestamps within each row, computes Pearson correlation on consecutive log-close differences, and computes percent change from first matched open to last matched close. Correlation requires at least five returns.

With the eight EUR and JPY bars held fixed, the oracle computes a correlation of `0.9447465951000085` and EUR and JPY moves of `+2.942510953095629%` and `+2.9425109530955975%`. The order of values displayed in the table below is correlation, EUR move, peer move.

Direct calls to the repaired production helpers on the same raw fixture returned correlation `0.9447465951000004`, EUR move `+2.942510953095634%`, and JPY move `+2.9425109530955895%` at each GBP coverage of 8, 3, and 0. All three calls matched eight EUR/JPY bars.

| GBP coverage | Baseline EUR/JPY | Fixed EUR/JPY |
| --- | --- | --- |
| 8 bars | `0.94 / +2.94% / +2.94%` | `0.94 / +2.94% / +2.94%` |
| 3 bars | `— / +1.51% / +2.94%` | `0.94 / +2.94% / +2.94%` |
| 0 bars | `0.94 / +2.94% / +2.94%` | `0.94 / +2.94% / +2.94%` |

The reverse case fixes EUR and holds the six matched EUR/GBP timestamps when changing JPY coverage through 8, 6, 3 and 0 matches. The finite fixtures with six matches each omit a different interior timestamp by shifting the peer bar 60 seconds. GBP stays at `0.79 / +2.84% / +4.19%`, with independent correlation `0.7856876361248906`. The paired planner continues to show EUR `1.13124`, GBP `1.36120`, and return correlation `0.79` across JPY changes.

| JPY coverage | Baseline EUR/JPY | Fixed EUR/JPY |
| --- | --- | --- |
| 8 matches | `0.97 / +2.84% / +2.94%` | `0.94 / +2.94% / +2.94%` |
| 6 matches | `— / +2.84% / +2.75%` | `0.98 / +2.84% / +2.75%` |
| 3 matches | `— / +2.84% / +1.42%` | `— / +1.51% / +1.42%` |
| 0 matches | `— / +2.84% / —` | `— / — / —` |

The six-match EUR/JPY oracle returns `0.9781487835530193`, with EUR and JPY moves of `+2.8396198962451966%` and `+2.7452560023966734%`. This case catches positional matching across a missing interior candle.

## Planner candle timing

The browser intercepts only market fixture requests. For each timing case, the test captures the drawer and local draft and sends the actual plan through the isolated research backend. It asserts the outgoing `POST /research/api/trades`, the HTTP 201 response, and readback through `GET /research/api/trades/{id}`. Both actions preserve the selected close prices and the machine `knowledge_cutoff_utc` across these stages.

| Scenario | Baseline evidence labeled the close | Fixed interval (UTC) | Cutoff (UTC) |
| --- | --- | --- | --- |
| H1 Record Decision, EUR availability known | July 6 10:00 | July 6 10:00–11:00 | July 6 11:02 |
| H1 Commit to Trade Plan, EUR available at 11:01 and GBP at 11:02, later EUR bar present | July 6 10:00 | July 6 10:00–11:00 | July 6 11:02 |
| H1 Record Decision, selects the later EUR bar with unknown availability | July 6 11:00 | July 6 11:00–12:00 | July 6 12:00 |
| H1 both actions, availability unknown | July 6 10:00 | July 6 10:00–11:00 | July 6 11:00 |
| M5 both actions, availability unknown | July 6 23:55 | July 6 23:55–July 7 00:00 | July 7 00:00 |

The baseline used the cutoff as the end of the displayed window, including cases where that cutoff was two minutes after the close. The fixed context ends at the interval close, and the evidence spells out the interval open, cutoff and per-symbol availability. In the later-primary case, Record Decision uses EUR `1.10300` while Commit to Trade Plan uses the earlier EUR `1.10200` and GBP `1.31200` prices.

## Commands

Run from `frontend`. The detached baseline used a separate pair of localhost ports and `TRADEFORGE_E2E_PYTHON` pointed at the workspace Python environment. Playwright created fresh backend storage for each run.

```powershell
npx playwright test e2e/evidence-matrix-pair-timing.spec.ts --reporter=line
npx playwright test e2e/evidence-matrix-pair-timing.spec.ts e2e/evidence-matrix-scope.spec.ts --reporter=line
```

The first command produced 8 expected assertion failures on the detached reviewed commit. The second command passed all 11 tests on the repaired source, including the eight new cases and the three existing scope and clock cases.
