# London reversal loss review and filtered entry test

21 December 2026 · EUR/USD versus GBP/USD · **No strategy qualified for orders.**

The filtered rule moved both five-year totals above zero. The later three years lost money on demo, and higher costs erased the later Exness gain. There is insufficient evidence of reliable profitability. Both variants are running as independent shadow observations in [Agents → Live AI](http://127.0.0.1:4180/?agentLive=1).

## What went wrong

I replayed the [original 104 executions](../../storage/research/market/ai-data/reversals/loss-review-v2/all.csv) from the [v2 study](LONDON_REVERSAL_V2.md), including 70 losses. The feeds share 18 signal hours. Counts across feeds describe executions and cannot be treated as independent market events.

The [loss-by-loss CSV](../../storage/research/market/ai-data/reversals/loss-review-v2/losses.csv) includes entry, exit, direction, stop, target, time to best price, adverse and favorable excursions, costs, SMT leadership, confirmation timing and the filtered verdict. All times are UTC. One R is the initial risk including exit slippage. Executable liquidation uses bid for longs and ask for shorts. Measurements stop at the actual exit tick, even where quotes share a timestamp.

| Best executable gain before a losing exit | Exness | Demo | Retained by filter |
|---|---:|---:|---:|
| Never positive | 3 | 7 | 0 |
| Positive but below +0.5R | 15 | 22 | 12 |
| +0.5R to below +1R | 8 | 6 | 3 |
| At least +1R | 3 | 6 | 0 |
| All losses | 29 | 41 | 15 |

- **Limited follow-through.** 47 losses never reached +0.5R. The median best executable gain for losers was about +0.29R on each feed. Of the 15 retained losses, 11 hit stops and four expired below entry. All eight retained demo losses peaked below +0.5R.
- **The target was ambitious for the horizon.** In 67 losses, the distance to 3R exceeded the median high-to-low range of the last three closed H1 candles. Across all trades the median required distance was 2.64 such ranges on Exness and 1.84 on demo. This describes the target geometry. It does not prove a smaller target would perform better. The 3R rule and holding limit stayed fixed.
- **Stop placement alone does not explain the losses.** Of 61 stopped trades, 60 had uninterrupted coverage to the original deadline. Only two subsequently touched their original 3R target by that deadline. One path had insufficient coverage. This check ignores any further adverse movement and is excluded from all entry decisions.
- **Execution matters.** On 21 short stops the ask reached the stop while the bid was still below it. All 70 losers also had adverse midpoint movement between fill and exit. The spread influenced the exit path, and removing costs at those same timestamps would still leave adverse price movement. A different stop convention could change the exit timestamp.
- **Gains reversed in some cases.** On 18 September 2026 the demo short at 1.14833 reached +1.76R before exiting at 1.14863 for −1.03R. The candidate would reject that first break because only GBP/USD swept its H1 reference. These observations explain the recorded path, without establishing an external market cause for each move.

## Decision change

The development interval was 21 December 2021 through 21 December 2023. I compared entry information in those two years, then fixed the following stricter rule for the replay. The study dates were used in earlier investigations, so the later sample is a chronological check with prior exposure.

1. Keep the original H1 gap, CRT sweep, strict first intrabar M5 break and SMT requirements. Require EUR/USD to take its own displacement candle's extreme while GBP/USD holds its corresponding extreme. The original accepts either direction of divergence.
2. At the first break, require one complete M5 candle between the completed sweep candle and the breaking candle. A break on the first tick after that intervening candle is eligible. An earlier break consumes the attempt. No delayed entry, candle-close confirmation of the breaking candle or second crossing is allowed.
3. Execute only on a later eligible quote using all original freshness, spread, slippage, stop, holding, exposure and session rules. The filter cannot grant order authority.

| First disposition of original trades | Losses | Winners |
|---|---:|---:|
| Only GBP/USD swept its H1 reference | 49 | 18 |
| EUR/USD swept, first break too early | 6 | 2 |
| Permitted by the filter | 15 | 14 |

The original version still detects the supplied 21 December 2026 example. The filtered rule rejects that profitable example because GBP/USD swept while EUR/USD held. It falls outside the replay period. No exception was added.

## Results

Five-year diagnostic simulation from 21 December 2021 through 20 December 2026. Each broker had 3,912 London hours. The original control ledgers and all per-window dispositions reproduced exactly. All 29 retained executions matched the original timestamps, risk and outcomes. Positive time exits count as winners.

| Feed | Original trades | Original net | Filtered trades | Filtered net | Filtered higher costs | Filtered drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Exness | 43 | −12.69R | 15 | +3.14R | +1.79R | 3.61R |
| MetaQuotes-Demo | 61 | −9.36R | 14 | +0.82R | −0.61R | 4.37R |

| Filtered diagnostic interval | Exness trades | Net | Higher costs | Demo trades | Net | Higher costs |
|---|---:|---:|---:|---:|---:|---:|
| Development | 8 | +2.63R | +2.01R | 10 | +3.49R | +2.51R |
| Later three years | 7 | +0.52R | −0.22R | 4 | −2.67R | −3.12R |

The single demo target accounts for +3R. Removing it gives −2.18R. No Exness trade hit 3R. Its gains came from time exits. A fixed 3R target does not imply every profitable trade earned 3R.

**Validation failed on both feeds, 0 of 36 months qualified.** The later years contained 2, 2 and 3 Exness trades and 2, 1 and 1 demo trades. The existing minimum is 60 per year. Peak calibration counts were 2 and 5 against 100 required. The training, distribution, stability, drawdown and stress requirements remain unchanged. No model was fitted and no reversal orders were authorized.

## Reproduction and evidence

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_review
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --candidate
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --candidate --demo
```

The review reads pinned local v2 archives. The study uses the current verified index and records the inventory with each replay. For the exact runs see the [Exness report](../../storage/research/market/ai-data/reversals/london-reversal-3/a145ad773b76414b948356a1696a0e95/report.json) and [demo report](../../storage/research/market/ai-data/reversals/london-reversal-3/demo/d5e227e5bc31482e94dcba0c2f247d01/report.json). The original worker uses `scripts.ai_reversal_live`. The separate filtered observer uses `scripts.ai_reversal_live --candidate`. Both are read-only and keep separate ledgers.
