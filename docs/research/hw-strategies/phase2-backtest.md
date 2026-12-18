# Three-Candle CRT with Phase 2 entries

**The new entries changed which trades filled. They did not consistently improve the entry price or outcome.** For AUDUSD H4 → M15 with CISD, fair value gaps produced positive totals on both feeds. On the smaller set of windows where both the gap and the Phase 1 level trade closed, the gap entry earned less on each feed.

[Comparison summary](phase2-results/summary.csv) · [Full case ledger](phase2-results/cases.csv) · [Phase 1 benchmark](three-candle-backtest.md) · [MyTreade and the 22 PDFs](mytreade.md)

## Run the comparison

In **Forex → Strategy Lab → Three-Candle CRT**, leave **Compare Phase 2 entries** checked. Choose a broker, pair, frame pair and inclusive dates. Select **Backtest CRT**. Use the MSS and CISD ledger buttons to change confirmation. Select a table row's entry button to see its trades, zone, formation, flip and order times. **Include unfilled setups** also shows rejections and expirations. The JSON download contains both confirmations, the baseline and all eight zone variants. Clear the checkbox for the original study alone.

Both versions are historical research only. No saved strategy, broker connection, signal monitor or live order is created.

## Results

**January 1, 2024 through December 15, 2026.** Each cell shows net R followed by the number of closed trades in parentheses. R measures each trade's return divided by its own initial stop distance. A dash means no closed trade. The baseline and each alternative simulate their own limit independently. The same market move may appear in multiple rows or columns. Do not sum them into a portfolio.

| Feed | Pair | Range → entry | Confirmation | Phase 1 level | FVG | Order block | Inversion FVG | Breaker |
|---|---|---|---|---:|---:|---:|---:|---:|
| MetaQuotes | GBPUSD | H4 → M15 | MSS | −3.71 (19) | −4.94 (11) | −2.05 (2) | −1.48 (6) | — |
| MetaQuotes | GBPUSD | H4 → M15 | CISD | +6.23 (40) | +0.42 (18) | −1.01 (1) | +0.22 (22) | −0.67 (1) |
| MetaQuotes | AUDUSD | H4 → M15 | MSS | −1.32 (16) | −0.87 (10) | +0.25 (5) | −1.15 (10) | −0.73 (1) |
| MetaQuotes | AUDUSD | H4 → M15 | CISD | +2.04 (45) | +6.21 (15) | +1.50 (3) | +0.34 (22) | −0.73 (1) |
| Exness | GBPUSD | H4 → M15 | MSS | −2.37 (11) | −3.72 (7) | −1.00 (1) | −3.02 (7) | −1.00 (1) |
| Exness | GBPUSD | H4 → M15 | CISD | −0.56 (25) | −0.74 (11) | −0.38 (2) | −0.25 (14) | −0.77 (2) |
| Exness | AUDUSD | H4 → M15 | MSS | −2.94 (7) | +0.32 (6) | −0.71 (2) | −0.05 (4) | +0.05 (1) |
| Exness | AUDUSD | H4 → M15 | CISD | −2.39 (23) | +0.65 (10) | — | +3.63 (12) | +0.05 (1) |
| MetaQuotes | GBPUSD | D1 → H1 | MSS | −0.31 (2) | — | — | +0.16 (1) | −0.07 (1) |
| MetaQuotes | GBPUSD | D1 → H1 | CISD | −5.21 (11) | −1.94 (5) | −0.27 (1) | +2.02 (6) | −0.07 (1) |
| MetaQuotes | AUDUSD | D1 → H1 | MSS | +2.63 (6) | +1.76 (2) | +1.68 (2) | +1.43 (4) | −0.50 (1) |
| MetaQuotes | AUDUSD | D1 → H1 | CISD | +3.24 (6) | +0.98 (4) | +0.08 (2) | +3.33 (7) | — |

Both Exness daily tests failed the unchanged continuity requirement. The local EURUSD archive was too short for the benchmark period. Other instruments and timeframes in the examples are outside this Phase 1 comparison.

### What changed on the same setups

For each broker, pair, frame and confirmation, the app pairs trades by the opening time of candle three and direction. The paired difference is the sum of zone R minus level R only where both exits are known. This subset omits trades made by just one variant. It cannot establish a causal effect or an independent estimate of profitability.

| AUDUSD H4 → M15, CISD then FVG | MetaQuotes | Exness |
|---|---:|---:|
| CRT windows with CISD | 65 | 35 |
| Eligible gap orders | 25 | 15 |
| Filled / closed | 16 / 15 | 10 / 10 |
| Wins / closed | 12 / 15 | 6 / 10 |
| Net R, all closed gap trades | +6.21 | +0.65 |
| Net R with an extra 0.5 pip per closed trade | +5.62 | +0.27 |
| Windows where both trades closed | 12 | 9 |
| Gap R on those windows | +4.54 | −0.12 |
| Phase 1 R on those windows | +7.52 | +0.84 |
| Paired difference | **−2.98R** | **−0.96R** |

Across 48 comparisons, 30 had a negative paired difference, nine were positive, two tied and seven had no common closed trade. Some comparisons have only one trade. The daily samples, order blocks and breakers in particular are sparse. The historical periods overlap the strategy development examples. There is no independent holdout here.

### Coverage and execution

The rerun reproduced all 842 original Phase 1 case records, including the original prices, fill times, exit times and returns. Four alternatives per record add 3,368 attempts for 4,210 ledger rows. Those are model attempts, not unique trades. The four Phase 2 models produced 246 closed outcomes and two unresolved fills. Both unresolved fills are MetaQuotes AUDUSD H4 gap attempts on October 27, 2026, one for each confirmation. The three unresolved baseline fills remain excluded as well.

The simulator uses archived bid/ask quotes and fixed-point prices. It checks partition hashes against the local manifests. The same five-minute quote-gap rule, session dates, stop one price point beyond candle two, target at candle one's opposite edge, and expiry five minutes before candle three ends apply to every variant. Stops can slip to the observed quote. No extra commissions or slippage are assumed in the main totals. The extra half-pip column is a cost sensitivity check with the same fills.

## How the source rules became code

MyTreade lessons 3–6 define direction, gap formation, freshness and failure. Lesson 11 provides the CRT gate. The [chart index](chart-index.csv) covers all 209 PDF pages. In particular, HW-5 pp. 3–8, HW-7 pp. 1–8, HW-9 pp. 1–8 and HW-12 pp. 10–13 show alternative entries. HW-8 repeats HW-7. The inversion rule comes from the Word text and diagram. No PDF was classified as a definite inversion example. Session, SMT, IPDA and Fibonacci filters belong to separate studies.

**Fixed research choices.** The sources do not give numeric thresholds or a single rule for choosing among overlapping zones. This implementation compares each type separately. It preserves Phase 1's market structure shift (MSS) and change in state of delivery (CISD) definitions. It then takes the first eligible creation or flip on or after confirmation within candle three. If several parents flip together it checks the newest first. The strategy may use up to 64 earlier child bars for context. An interruption between bar timestamps clears the zone history.

| Entry | Eligibility and reference price |
|---|---|
| Fair value gap (FVG) | Strict wick separation between bars A and C using the app's gap calculation. Bar B must point in the gap direction with body at least 50% of its range. The gap becomes available at C's close. |
| Fresh order block (OB) | Require the same FVG and a directional break of structure (BOS) or MSS on B or C. Take the last opposing candle in the five bars before B, using its full wick interval. Require a close departing the block. A later touch before formation consumes it. Each origin creates at most one block. The Phase 1 sweep supplies the liquidity context. The notes leave the extra liquidity criterion unfinished. |
| Inversion FVG | The first close through an opposite gap's far edge must trade through the original interval. Reverse the direction and preserve the original bounds. A wick alone or a jump entirely past the zone cannot qualify. Test a later retest as a limit entry without requiring a second rejection candle. |
| Breaker | Start with a valid opposite OB. A close through its far edge must intersect the block and coincide with a BOS or MSS in the new direction. Use the same block on the later retest. An ordinary OB touch cannot create a breaker. |

BOS requires two rising swing highs and lows for a bullish continuation or two falling highs and lows for a bearish continuation. Use two completed bars on each side of each pivot and the first close beyond the latest relevant pivot. For each eligible zone, require a close beyond the near edge, an entry strictly between the CRT stop and target, and a later executable quote. The long limit is the upper bound, the short limit the lower bound. A fresh block is retired if the bid touches and leaves it before the spread permits a fill. No second visit is traded.

**Interpretation.** Switching the entry changes both the trades taken and each trade's risk distance. A positive total with fewer fills is not proof of superior execution. Keep the baseline available for comparison.

## Reproduction and evidence

Run from the repository root with the same local archives and a new output folder.

```powershell
python -m scripts.three_candle_report storage/crt-phase2-repeat --phase2 --start 2024-01-01 --end 2026-12-15
```

The API accepts `phase2: true` on `POST /research/api/three-candle-crt/backtest`. Omission retains the original response. The baseline version is `MYTREADE_CRT_1` and the zone version is `MYTREADE_CRT_ZONES_1`. Compare manifest hashes before comparing runs. The CSVs use decimal prices, UTC timestamps and Unix milliseconds for fills and exits. A missing matched difference means no common closed trades or a baseline row. For zero closes the raw sum is zero and the app shows a dash.

[Zone logic](../../../research_backend/app/crt_entries.py) · [Shared fill simulator](../../../research_backend/app/three_candle_crt.py) · [Archive reader](../../../research_backend/app/three_candle_backtest.py) · [Report command](../../../scripts/three_candle_report.py)
