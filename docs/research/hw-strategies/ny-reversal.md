# New York reversal · Intrabar break or M5 close

**Neither timing rule made money across the four pairs on either feed.** Intrabar performed better on MetaQuotes by 5.18R. Waiting for the candle close performed better on Exness by 5.31R. No pair produced positive five-year totals with the same timing rule on both feeds. The daily inversion strategy had the strongest positive return per closed trade on both feeds, with only 25 and 22 closes.

[Summary](ny-reversal-results/summary.csv) · [Annual results](ny-reversal-results/annual.csv) · [Trade ledger](ny-reversal-results/fills.csv) · [Matched trades](ny-reversal-results/matched.csv) · [Daily sweep sensitivity](ny-reversal-results/daily.csv)

## Comparison

The study covers 18 December 2021 through 17 December 2026 inclusive. The archived feeds supplied 804,953,372 primary bid/ask quotes across 1,304 FX weekdays per pair. Reusing those same quotes for peer checks does not increase the count. Each row below is a separate historical simulation.

| Strategy | MetaQuotes R | Closed | Max DD R | Exness R | Closed | Max DD R |
|---|---:|---:|---:|---:|---:|---:|
| Daily CISD and inversion FVG (P2) | +6.66 | 25 | 1.13 | +3.09 | 22 | 3.17 |
| H4/M15/M1 MSS and FVG (P3) | +4.15 | 76 | 3.79 | +0.37 | 45 | 3.00 |
| Original session rules (P7) | −4.46 | 81 | 14.15 | +3.78 | 62 | 6.97 |
| Intrabar break | −48.12 | 411 | 70.74 | −30.42 | 328 | 37.57 |
| M5 candle close | −53.30 | 319 | 64.01 | −25.10 | 258 | 37.37 |

All models use one R of initial risk per trade. Closed R is summed in exit order without compounding. Drawdown is calculated on closed returns. Positions in different USD pairs can overlap. Both timing rules can trade the same opportunity, so adding them would double-count exposure. The three reference runs reproduced the previous saved evidence on every pair and feed.

### Net R by pair with closed trade counts

| Pair | MetaQuotes intrabar | MetaQuotes close | Exness intrabar | Exness close |
|---|---:|---:|---:|---:|
| EURUSD | +11.16 (122) | +3.95 (97) | −5.82 (99) | −14.79 (78) |
| NZDUSD | −14.14 (76) | −15.17 (56) | −6.42 (58) | −3.72 (46) |
| GBPUSD | −30.91 (129) | −27.33 (106) | −1.12 (106) | +8.44 (87) |
| AUDUSD | −14.23 (84) | −14.75 (60) | −17.05 (65) | −15.04 (47) |

### Net R by year ending 17 December

| Year | MetaQuotes intrabar | MetaQuotes close | Exness intrabar | Exness close |
|---|---:|---:|---:|---:|
| 2022 | −27.34 | −26.32 | −7.19 | −4.81 |
| 2023 | −8.38 | −10.27 | −6.33 | −10.79 |
| 2024 | −3.91 | +3.36 | −5.68 | +0.04 |
| 2025 | −21.77 | −18.78 | −15.92 | −16.93 |
| 2026 | +13.28 | −1.29 | +4.71 | +7.38 |

### What waiting changed

- On MetaQuotes the 319 opportunities closed under both rules returned −53.30R apiece. The 92 additional intrabar closes contributed +5.18R.
- On Exness the 258 opportunities closed under both rules earned −28.12R intrabar and −25.10R on the close. The other 70 intrabar closes lost 2.30R. Waiting reduced the total loss, although the average loss per close was slightly higher.
- Removing both example dates, 9 and 15 December 2026, leaves −52.90R intrabar and −56.13R on the close for MetaQuotes. Exness returned −35.17R and −27.91R. Both examples informed the design, so these results need independent validation.

## Trading costs and data quality

Archived spreads enter through executable quotes. Buy limits use ask and sell limits use bid. Exits use the reverse side. Stops take adverse gaps and target prices cap favorable gaps. Net R deducts five points once per close before dividing by the initial stop distance. This is an assumed 0.5 pip round-trip execution cost. Separate commission is assumed zero and no overnight carry is applied to same-session closes. Actual account charges and slippage are unknown.

| Feed and entry | Spread only | Extra 0.5 pip | Extra 1 pip | Daily sweep required at 0.5 pip |
|---|---:|---:|---:|---:|
| MetaQuotes intrabar | −23.46 | −48.12 | −72.79 | −13.58 (139) |
| MetaQuotes close | −34.18 | −53.30 | −72.42 | −17.83 (110) |
| Exness intrabar | −10.20 | −30.42 | −50.64 | −9.44 (111) |
| Exness close | −9.08 | −25.10 | −41.13 | −9.02 (93) |

Requiring a daily sweep is a separate replay. It reduces trade counts and leaves negative totals in all four tests. The default comparison does not require this filter.

I checked all 1,560 selected setups against the hourly references and verified 1,334 simulated entries and 1,316 exits against source ticks. The other 18 fills across ten pair, date and feed combinations have no verified exit. MetaQuotes has six unresolved intrabar fills and four close fills. Exness has four of each. They are excluded from performance. One earlier P3 position is also unresolved. The summary and annual totals reconcile to the ledger. Differences in quotes and coverage change which setups qualify.

## Rules used for both entry timings

1. Start the FX day at 17:00 New York, using same-feed EURUSD/GBPUSD and AUDUSD/NZDUSD pairs in either direction. The first daily quote can be up to 15 minutes late. Later gaps over five minutes truncate the stream.
2. Require a completed H4 sweep and close inside the prior range. H4 may take both sides. Require the H1 candle starting at 06:00, 07:00, 08:00 or 09:00 to sweep only one edge and close inside its predecessor. No order can arm before 07:00. The optional daily filter requires a sweep of the previous completed FX day's corresponding extreme.
3. At H1 close, compare the reclaim hour with each instrument's earlier extremes over the preceding two through six hours. Use the shortest window where the prior extremes are within one hour of each other and only one instrument strictly breaks its own extreme while the other holds strictly inside. Compare lows for longs and highs for shorts. The alternative session setting compares the developing New York range against 17:00–07:00 and requires a sweep hour starting at or after 07:00.
4. Freeze the first qualifying setup per pair and day. For a long, prefer the prior H1 high if it is a confirmed swing high. Otherwise use the last intact lower M5 swing high before the sweep extreme, with one bar on each side. The fallback CISD level is the opening price of the last opposing run into the sweep. Reverse for shorts.
5. At H1 close, freeze the near edge of the latest fresh directional M5 fair value gap formed from the sweep onward, if between stop and trigger. Otherwise use the broken level. The stop sits one point beyond the H1 sweep. The gross target is twice that risk. Reject invalid geometry or a target already exceeded at the reclaim close.
6. If the H1 closes beyond the trigger, both orders can arm at that close. Otherwise one waits for the first strictly crossing bid tick, the other for the first completed M5 close beyond the same level. Neither can fill at its decision timestamp. A subsequent retest must fill before 11:00. A prior stop or target breach invalidates the setup. Exit from 16:55 on the first executable quote before rollover.

The simplified entry-price rules are assumptions drawn from the charts. On 9 December the intrabar model entered EURUSD at 1.08701 on MetaQuotes and 1.08699 on Exness. Both reached their own 2R target. Both close orders missed the retest. On 15 December both variants armed together on each feed and reached 2R. These reconstructions do not establish a third party's actual fill.

## Reproduction

In Strategy Lab → Three-Candle CRT → NY reversal, choose the pair, archive, dates and costs. The default comparison uses hourly extremes, first sweep hour 06:00, a fresh FVG or level, and no mandatory daily sweep. Select either timing row or Original session rules to inspect its ledger. The benchmark retains its own historical rules with the same dates and costs.

Run the following from the repository root with verified archives installed and a fresh evidence directory. Use a separate folder for each alternative. The batch runner accepts `--require-daily`, `--level-only`, `--smt-reference session` and `--first-hour 7`.

```powershell
python -m scripts.crt_pair_study storage/ny-study/evidence --broker mt5 --ny-reversal
python -m scripts.crt_pair_study storage/ny-study/evidence --broker exness --ny-reversal
python -m scripts.crt_pair_study storage/ny-study/evidence --report --ny-reversal
```
