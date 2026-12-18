# Three-Candle CRT · Phase 1 results

**The four-hour CISD gains on MetaQuotes did not repeat on Exness.** The daily study produced only 2–11 closed trades per comparison. These results do not establish a stable edge.

Open **Forex → Strategy Lab → Three-Candle CRT**. Select the local tick archive, pair, frames and inclusive FX dates. **Backtest CRT** runs two independent confirmation rules. Use the ledger buttons to switch between them. **Include unfilled setups** shows missed entries and cancellations. **Download evidence JSON** includes exact event times, levels, outcomes, archive digest and version. This is a historical research tool. It neither replaces the chart CRT indicator nor sends orders.

[Summary CSV](phase1-results/summary.csv) · [All 842 branch attempts](phase1-results/cases.csv) · [Source rules W11](mytreade.md) · [Integration plan](README.md)

## Results for 1 January 2024 through 15 December 2026

Each row tests the period independently. MSS is market structure shift. CISD is change in state of delivery. One R is the original entry-to-stop distance for that trade. Net R sums closed trade results in those units. Drawdown is the largest peak-to-trough drop on the closed-trade R curve. Pips and R can have different signs because stop distances differ. No account balance or compounding is assumed.

| Archive | Pair | Range → entry | Rule | Setups | Confirmed | Fills | Closed | Wins | Net R | Drawdown R | R after extra 0.5 pip |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MetaQuotes | GBPUSD | D1 → H1 | MSS | 22 | 4 | 2 | 2 | 0 | −0.31 | 0.31 | −0.33 |
| MetaQuotes | GBPUSD | D1 → H1 | CISD | 22 | 14 | 11 | 11 | 4 | −5.21 | 5.68 | −5.35 |
| MetaQuotes | AUDUSD | D1 → H1 | MSS | 16 | 6 | 6 | 6 | 4 | +2.63 | 0.49 | +2.52 |
| MetaQuotes | AUDUSD | D1 → H1 | CISD | 16 | 7 | 6 | 6 | 4 | +3.24 | 0.13 | +3.12 |
| MetaQuotes | GBPUSD | H4 → M15 | MSS | 116 | 24 | 19 | 19 | 7 | −3.71 | 4.36 | −4.26 |
| MetaQuotes | GBPUSD | H4 → M15 | CISD | 116 | 51 | 41 | 40 | 26 | +6.23 | 1.78 | +4.66 |
| MetaQuotes | AUDUSD | H4 → M15 | MSS | 137 | 23 | 17 | 16 | 8 | −1.32 | 3.10 | −1.86 |
| MetaQuotes | AUDUSD | H4 → M15 | CISD | 137 | 65 | 45 | 45 | 25 | +2.04 | 6.68 | +0.002 |
| Exness | GBPUSD | H4 → M15 | MSS | 68 | 14 | 11 | 11 | 5 | −2.37 | 2.37 | −2.70 |
| Exness | GBPUSD | H4 → M15 | CISD | 68 | 30 | 25 | 25 | 14 | −0.56 | 3.34 | −1.56 |
| Exness | AUDUSD | H4 → M15 | MSS | 62 | 12 | 7 | 7 | 2 | −2.94 | 2.94 | −3.24 |
| Exness | AUDUSD | H4 → M15 | CISD | 62 | 35 | 24 | 23 | 10 | −2.39 | 4.43 | −3.44 |

- **Coverage differs.** Of 4,632 possible H4 windows per pair, MetaQuotes had enough preceding bars for 4,395 GBPUSD and 4,387 AUDUSD windows. Exness had 3,177 and 3,377 respectively. Both Exness D1 runs lacked sufficient contiguous history under the same five-minute gap rule. The comparison measures feed and coverage sensitivity together.
- **Three fills have no verifiable exit.** MetaQuotes GBPUSD CISD on 2025-08-04, MetaQuotes AUDUSD MSS on 2026-10-27 and Exness AUDUSD CISD on 2024-04-18 are marked `unresolved_fill`. Their returns are unknown and excluded. An interrupted study cannot establish the final account outcome.
- **Costs matter.** Observed bid/ask spreads are included. Commission and extra slippage are zero. The last column deducts an illustrative extra 0.5 pip from each closed trade without changing the fills. It removes nearly all the four-hour MetaQuotes AUDUSD CISD gain.
- **No independent holdout.** The archives overlap in calendar time, as do some development examples. The same setup may appear in both confirmation branches. Do not sum rows as a portfolio. The strongest aggregate row, MetaQuotes GBPUSD H4 CISD, earned +4.51R in 2024, +2.06R in 2025 and −0.33R in 2026 through the cutoff.

## What was implemented

The [detector](../../../research_backend/app/three_candle_crt.py) implements the written tap → adjacent sweep and inside close → lower-frame confirmation and retest sequence. The bullish and bearish cases use the stop beyond candle two and the opposite edge of candle one as target. The notes also mention next liquidity, but do not specify which level. This version uses the explicit range target only. The following mechanical choices make the study reproducible.

1. **Price and clock.** Build bid candles from UTC ticks for FX days ending at 17:00 New York. Name the session by its closing date. H4 bars start from the same rollover. Skip scheduled weekends and use adjacent trading bars across them. Warm up with up to 40 prior calendar days.
2. **Candle one.** Find a strict swing low for support or high for resistance with one completed neighbor on each side, among up to 20 prior higher-frame bars. Use the latest matching level with no intervening close through it. Candle one must trade through or touch that price and close on the defended side.
3. **Candle two.** Require a strictly lower low for a buy or higher high for a sell, then a strictly inside close. Reject a double raid. A lower-frame reclaim during candle two cannot trigger a trade.
4. **Candle three.** Use the first eligible lower-frame confirmation per branch. Start with up to 64 preceding child bars. MSS requires a close through the latest lower swing high for a buy or higher swing low for a sell, compared with the previous swing of the same type. Use two completed bars on each side and require a directional body of at least half the break candle's range. CISD requires a close through the first open of the immediately preceding opposing run. A doji ends a run. Neither branch requires SMT or an additional gap.
5. **Retest.** Treat the broken price as the retest level. Place a resting limit strictly after confirmation. Before entry, a bid reaching the target or stop cancels the idea. If the first executable fill also crosses the stop, book the fill and apply the adverse exit. Buy on ask and sell on bid with no favorable limit improvement. Use the reverse side to exit. The stop sits one point (0.00001) beyond the raid. A stop gap uses the observed exit quote. Cap favorable target fills at the target.
6. **Expiry.** Cancel pending entries five minutes before candle three ends. Time-exit an open position at the first executable quote from that cutoff within candle three. Only one position per branch per third candle is possible.
7. **Evidence.** The [archive reader](../../../research_backend/app/three_candle_backtest.py) checks the manifest feed, units, dates, partition hashes, row counts, quote ordering and bid/ask validity. A gap over five minutes within a higher-frame window stops the replay at its contiguous prefix and resets history. Leading and trailing pauses are measured to the window boundaries. An interrupted open fill stays unresolved. Coverage does not guarantee every market tick was recorded.

## Reproduce

Use the project environment with its existing MetaQuotes and Exness archives in `storage/midnight-history` and its `exness` subdirectory. EURUSD's available local tick history was too short for this study. No broker connection is needed. Choose a new output directory for each run.

```powershell
python -m scripts.three_candle_report storage/crt-repeat --start 2024-01-01 --end 2026-12-15
```

Compare the manifest SHA-256 values in the summary before comparing results. The [batch command](../../../scripts/three_candle_report.py) and the app's `POST /research/api/three-candle-crt/backtest` endpoint use the same engine. Times with a UTC suffix in the CSV use ISO 8601. Fill and exit timestamps ending in `_ms` use Unix milliseconds. JSON prices are integer points scaled by 100,000. CSV prices are decimal quotes.
