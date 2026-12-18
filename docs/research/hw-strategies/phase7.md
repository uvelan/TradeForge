# Phase 7 · New York session SMT and M5 retest

**Phase 2 held up best across the two feeds.** Phase 7 lost 4.46R on MetaQuotes-Demo and earned 3.78R on Exness Standard. At an extra pip per round trip it lost on both. AUDUSD was the only Phase 7 pair to remain positive on both feeds at that higher cost. It had just 19 and 14 closes.

[Pair and strategy summary](phase7-results/summary.csv) · [Annual results](phase7-results/annual.csv) · [Trade ledger](phase7-results/fills.csv)

## Five-year comparison

The replay covered 18 December 2021 through 17 December 2026, inclusive. It used 804,953,372 primary bid/ask observations across 1,304 FX weekdays per pair per feed. Quotes reused for peer checks are counted once. Each model used the same 0.5 pip round-trip allowance on top of executable spreads. Each feed represents a separate simulation.

| Feed | Strategy | Closed | Net R | Mean R | Win rate | Max drawdown R | Profit factor | Positive / active years |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| MetaQuotes | P2 | 25 | +6.66 | +0.266 | 60.0% | 1.13 | 3.72 | 3/4 |
| MetaQuotes | P3 | 76 | +4.15 | +0.055 | 52.6% | 3.79 | 1.31 | 4/5 |
| MetaQuotes | P7 | 81 | −4.46 | −0.055 | 38.3% | 14.15 | 0.91 | 3/5 |
| MetaQuotes | All three | 182 | +6.35 | +0.035 | 47.3% | 13.39 | 1.09 | 3/5 |
| Exness | P2 | 22 | +3.09 | +0.141 | 68.2% | 3.17 | 1.90 | 4/4 |
| Exness | P3 | 45 | +0.37 | +0.008 | 53.3% | 3.00 | 1.05 | 3/5 |
| Exness | P7 | 62 | +3.78 | +0.061 | 40.3% | 6.97 | 1.10 | 3/5 |
| Exness | All three | 129 | +7.25 | +0.056 | 49.6% | 7.31 | 1.15 | 4/5 |

P2 uses D1/H1 CISD and an inversion FVG. P3 uses H4/M15/M1 MSS and a child FVG without mandatory SMT. Both reruns reproduced the [previous evidence](phase23-costs.md). One P3 MetaQuotes AUDUSD fill on 27 October 2026 still lacked an exit before rollover. All 143 P7 fills had verified exits.

“All three” takes every independent signal with one initial stop distance of risk per trade, without compounding or a shared exposure cap. There were up to three verified positions at once. Drawdown measures cumulative closed R in exit order. Adding P7 to P2 and P3 changed MetaQuotes total return from +10.81R to +6.35R and drawdown from 2.79R to 13.39R. Exness return moved from +3.47R to +7.25R and drawdown from 4.46R to 7.31R.

## Pair results in R

| Pair | MetaQuotes P2 | P3 | P7 (closes) | Exness P2 | P3 | P7 (closes) |
|---|---:|---:|---:|---:|---:|---:|
| EURUSD | +2.22 | +1.97 | +0.24 (17) | +1.79 | −0.27 | +2.45 (14) |
| NZDUSD | −0.58 | +4.30 | +0.15 (18) | −0.68 | +3.23 | −6.27 (15) |
| GBPUSD | +1.94 | −1.94 | −6.93 (27) | +0.42 | −3.77 | +5.29 (19) |
| AUDUSD | +3.08 | −0.18 | +2.08 (19) | +1.56 | +1.18 | +2.31 (14) |

## Phase 7 by year ending 17 December

| Feed | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|
| MetaQuotes | −9.72 | +1.14 | +4.34 | −4.23 | +4.01 |
| Exness | −2.53 | −0.53 | +2.38 | +1.59 | +2.86 |

## Costs and sensitivity

| Feed | Model | Archived spreads only | Extra 0.5 pip | Extra 1 pip |
|---|---|---:|---:|---:|
| MetaQuotes | P2 | +7.01 | +6.66 | +6.31 |
| MetaQuotes | P3 | +6.75 | +4.15 | +1.55 |
| MetaQuotes | P7 | +1.66 | −4.46 | −10.58 |
| MetaQuotes | All three | +15.41 | +6.35 | −2.71 |
| Exness | P2 | +3.40 | +3.09 | +2.79 |
| Exness | P3 | +1.53 | +0.37 | −0.78 |
| Exness | P7 | +8.34 | +3.78 | −0.78 |
| Exness | All three | +13.27 | +7.25 | +1.23 |

Spreads enter through executable ask/bid prices. Stops use the first crossing quote, including adverse gaps. Favorable exits are capped at the target. Additional execution costs are modeled, with zero separate commission assumed and no overnight financing on same-session closes. Five points equal 0.5 pip on these pairs. Net R equals gross points minus extra points, divided by the initial stop distance in points. The 2R target is before extra costs.

## Why the feeds differ

- Across 5,216 pair-days per feed, missing prior daily history or gaps prevented full evaluation on 1,026 MetaQuotes and 1,554 Exness pair-days. Across the 3,174 pair-days with neither exclusion on either feed, P7 earned +2.62R from 54 MetaQuotes trades and +1.45R from 53 Exness trades. This retrospective comparison depends on data availability.
- Only 44 trades matched on pair, direction and FX day. They returned +5.98R and +2.10R respectively. On GBPUSD, 15 such trades returned +3.36R and +3.48R. The other 12 MetaQuotes trades lost 10.30R and the other four Exness trades earned 1.81R. Same-day matches need not share entry times. Selecting only matches after the fact would bias the test.
- By trigger, MetaQuotes had 37 internal MSS closes (−2.20R) and 44 CISD closes (−2.27R). Exness had 21 MSS closes (+3.24R) and 41 CISD closes (+0.54R).
- The example used to define the rules is inside the sample. Removing 15 December 2026 across all pairs removes two winning longs per feed and leaves −8.33R on MetaQuotes and −0.09R on Exness. The small sample, shared USD exposure and strategy selection make these exploratory results.

## Rules and timing

1. Pair EURUSD with GBPUSD and AUDUSD with NZDUSD in either direction. Both instruments use the selected broker's tick archive. Use bid candles anchored to 17:00 New York. Allow 15 minutes for the first daily quote and five minutes for subsequent gaps. Require the previous completed FX day on the primary.
2. For a long, the current day through H1 reclaim must have swept the previous day's low. Require a completed H4 candle since rollover that swept its predecessor's low and closed inside its range. The H4 candle may sweep both sides. Reverse for shorts.
3. The hour starting at 07:00, 08:00 or 09:00 New York must sweep only the appropriate edge of the preceding hour and close strictly inside. Use the last M5 bar reaching the H1 sweep extreme. Look for a later M5 shift within that hour or the next. A fresh breach after the H1 close invalidates the pending setup before arming.
4. Freeze each pair's 17:00–07:00 range. For bullish session SMT one running NY low must be lower and the other higher than its own frozen low. Reverse for highs on shorts. Require the same leader both before the trigger bar and at arming. Session SMT is distinct from the paired swing detector in Phase 3.
5. Start M5 history at 06:00. Internal MSS uses a one-bar pivot on either side, a lower swing high for longs or higher swing low for shorts, and a fresh directional close through it with body at least half the range. CISD uses the first open of the preceding opposing candle run. Prefer MSS if both trigger. Arm only after both closes and only while price remains beyond the level.
6. Take the first qualified limit per day at the broken level. Only later ticks can fill. Put the stop one point beyond the H1 sweep and target twice the risk. Cancel if the target or invalidation level is reached before a fill. Unfilled limits expire at 11:00 New York. Time-exit open trades on the first available quote from 16:55 before rollover. An interrupted open fill remains unresolved.

### Reference example

On 15 December 2026 both feeds detected the EURUSD M5 break at 18:10 India time and waited for the H1 close at 18:30. The first eligible retest filled around 18:30:01, about ten minutes earlier than the third-party drawing suggested. MetaQuotes entered at 1.07326 and targeted 1.07482. Exness entered at 1.07327 and targeted 1.07485. The stop was 1.07248 on both. Each earned approximately +1.94R after the allowance. The chart's exact fill time was never verified.

## Reproduction

Open **Strategy Lab → Three-Candle CRT → NY reversal** and select **Original session rules** in the comparison. Choose the pair, feed, dates and extra cost. The panel defaults to 0.5 pip. Use the ledger or download its JSON. The [entry timing study](ny-reversal.md) explains the configurable rules.

With the verified local archives installed, run these commands from the repository root using a fresh output folder. The batch report places three CSVs in the parent of the evidence folder. Reports include all saved phases. Passing `--phase7` to the report command requires Phase 7 evidence on every pair and feed. Mixed phase sets are rejected before writing any CSV.

```powershell
python -m scripts.crt_pair_study storage/phase7-rerun/evidence --broker mt5 --phase7
python -m scripts.crt_pair_study storage/phase7-rerun/evidence --broker exness --phase7
python -m scripts.crt_pair_study storage/phase7-rerun/evidence --report --phase7
```
