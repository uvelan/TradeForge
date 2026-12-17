# Midnight order and exit audit · December 17, 2026

This is a historical replay, separate from independent forward validation. The study used both pairs on MetaQuotes Demo, Exness Standard and Dukascopy across 9,170 pair sessions. The MetaQuotes and Exness histories cover January 2021 through December 16, 2026. Dukascopy ends August 31, 2026. All six historical and spread ledgers matched their respective prior SHA-256 hashes. The registered policy, thresholds, frozen training data and prospective ledgers were left unchanged.

## Why two additional orders filled

There were 20 extra broker observations but only 19 distinct pair, time and direction combinations. The confirmation and spread policies found the same 20. They should count once per broker when comparing additional entries.

| Feed and pair | Additional | Stale | Progress limit | Fills |
| --- | ---: | ---: | ---: | ---: |
| MetaQuotes AUDUSD | 4 | 3 | 0 | 1 |
| MetaQuotes GBPUSD | 9 | 8 | 1 | 0 |
| Exness AUDUSD | 1 | 1 | 0 | 0 |
| Exness GBPUSD | 4 | 2 | 1 | 1 |
| Dukascopy AUDUSD | 1 | 1 | 0 | 0 |
| Dukascopy GBPUSD | 1 | 1 | 0 | 0 |

- Sixteen orders expired after a gap longer than five seconds. Observed gaps ranged from 5.049 to 17.795 seconds with a median of 6.565 seconds. In 13 cases the executable side reached the price later, with a median delay of 503.325 seconds after cancellation. Three never touched before 05:00 New York.
- Two other orders were cancelled when executable progress reached 75.00% and 76.47% of the distance to target. Both touched the limit later. Neither required price to reach the full target.
- The two fills were MetaQuotes AUDUSD short on December 1, 2023 (−1.021R, stopped one point beyond the planned stop) and Exness GBPUSD long on January 21, 2025 (−0.486R, close through the gap). The first never showed a favorable executable price. The second moved 0.565R in favor before reversing.
- None of the 18 missed entries crossed on the required ask for buys or bid for sells before the applicable cancellation. A late touch is diagnostic only. No order is reinstated. A gap in quote updates by itself does not establish a broker disconnect.

All 159,731 ticks across the 20 verification windows matched the daily partitions, including quote order, millisecond timestamps, bid and ask. MetaQuotes was checked through a fresh read-only terminal query for 13 windows and Exness through five freshly downloaded monthly ZIPs. The two Dukascopy windows matched the hash-verified monthly source. Independent direct BI5 refreshes were rate limited with HTTP 429.

## Why the win rate is low

| Historical policy | Orders | Fills | Wins | Win rate | Net R |
| --- | ---: | ---: | ---: | ---: | ---: |
| Phase 5 | 177 | 51 | 16 | 31.37% | +3.045 |
| Discovery alone, disjoint orders | 197 | 53 | 16 | 30.19% | +1.539 |
| Phase 6 confirmation | 173 | 42 | 11 | 26.19% | −5.172 |
| Phase 6 spread history | 177 | 47 | 14 | 29.79% | −0.507 |

The phase 5 control had 31 losses at gap invalidation and four stop losses. A full three-minute bid candle closed beyond the far side of the gap for every invalidation. These exits cost 16.419R in total. Twenty-four of the 35 losing trades never moved 0.5R in favor before exit. Price continuation was often weak after the retracement. This does not establish that delaying the protective exit would improve results.

The confirmation policy lost 27 trades to gap invalidations and four to stops. It removed five winners worth 9.732R and six losses worth 3.021R from the control, then added two losses costing 1.506R. Three of those removed winners were observations of the same August 7, 2024 GBPUSD signal on different feeds. Summed R across feeds is not a portfolio return. There is no basis here to promote either challenger or relax freshness, exit or spread requirements.

## Reproducible checks

The spread replay omitted the discovery field on resimulated sessions. The report now recovers it from the matching primary case after checking case identity, cutoff and plan. The repaired exports distinguish 17 three-candle range breaks and three evening-gap cases in each policy. Summary counts use actual order and fill events. Win rate uses closed results only, and is blank if no trade closed.

The local rerun is in `storage/runtime/midnight-fill-review-20261217`. The source captures are local research data. The audit command independently recomputes timing, quote-side touches, reasons and realized returns from the pinned tick partitions for this sample. It fails on mismatches or unsupported terminal triggers. Running it on a different study without extra source captures labels source checks as missing.

```powershell
$root = 'storage/runtime/midnight-fill-review-20261217'
$py = '.\.venv\Scripts\python.exe'
& $py -m scripts.midnight_forward_report $root
& $py -m scripts.midnight_discovery_audit $root
& $py -m scripts.midnight_order_audit $root
```

The order-level outputs include `additional.csv`, `orders.csv` and `source-checks.csv`. The `replay` field is relative to the TradeForge origin. Do not use these post-session fields to train same-session decisions.
