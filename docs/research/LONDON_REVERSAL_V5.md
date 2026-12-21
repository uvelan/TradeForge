# London reversal · 3R pace at the first break

21 December 2026 · **Both feeds failed validation.** The new filter improved five-year totals and reduced drawdown. It produced just one 3R hit. Both feeds lost money in the later three years. The live comparison remains an independent shadow observer with no order authority.

[Agents → Live AI](http://127.0.0.1:4180/?agentLive=1) offers **3R pace** beside Original, Filtered and Structure. The separate momentum paper worker stayed running.

## What happened to all 16 losses

The [Structure baseline](LONDON_REVERSAL_V4.md) had 32 executions. Six of its 16 losses had entered when pair selection changed. Ten were carried forward from the previous filter. Eleven hit their stops and five expired below entry. None of the 11 reached the original target after the stop within the original time limit. Two never showed any positive liquidation value, 12 peaked above zero but below +0.5R, and two peaked between +0.5R and +1R. Every loss required a move larger than the median of the last three hourly ranges. So did every winner.

[Every loss](../../storage/research/market/ai-data/reversals/momentum-review/losses.csv) and [all executions](../../storage/research/market/ai-data/reversals/momentum-review/all.csv) include UTC decision, fill and exit times, historical prices, recorded outcome, first veto, required and observed pace, best and worst executable R, and historical context. The files retain the baseline outcome even when the new rule blocks entry. The two feeds cover overlapping dates, so the counts describe simulated executions.

| First decision on the baseline trades | Losses | Winners |
|---|---:|---:|
| Five-minute pace too slow | 4 | 3 |
| Ten-minute pace too slow | 6 | 4 |
| Target became harder to reach at the next quote | 1 | 0 |
| Accepted | 5 | 9 |

Four of the five retained losses stopped out and one timed out. Their best gains ranged from −0.05R to +0.87R. The original five-year sample contained one 3R hit and 15 profitable time exits. The new sample retained the one hit and eight profitable time exits. One hit is insufficient to learn a reliable target-hit probability.

## Decision before the fill

The strategy keeps H1 gap selection, directional EUR/USD versus GBP/USD SMT, the sweep and reclaim, the completed M5 pause, and the first strict intrabar CISD crossing. It keeps the stop beyond the sweep, the 3R target, the original clock and the shared cost, exposure, loss and validation rules.

1. At the first break, estimate the executable entry at the ask for longs or bid for shorts, with the original adverse tick. Include exit slippage in initial risk and in the 3R price. Measure the remaining distance from the current liquidation bid for longs or ask for shorts. Divide by the exact remaining minutes to the fixed deadline. This includes the spread and any elapsed fraction of the signal minute.
2. Sample prior EUR/USD midpoints at one-minute intervals measured back from the actual break. The triggering quote supplies the endpoint. Later quotes sharing its timestamp cannot alter the signal. Reject gaps over one minute. Calculate the directed one-minute change and the average directed speed over five and ten minutes.
3. Both average speeds must cover the required pace if sustained. The latest minute must point toward the target. Remove the strongest one-minute contribution from the last five and require positive progress in the remainder. A failed first break expires. No later crossing rescues the setup.
4. At the first later executable quote, recalculate the cost-adjusted distance and remaining time. Reject a more demanding fill when the frozen speed no longer covers it. Never widen the stop or extend the deadline.

This is a constant-speed feasibility test. It cannot establish that momentum will persist. The five- and ten-minute windows and burst checks are design choices informed by the development sample. The CSV uses points per minute, where ten EUR/USD points equal one pip. The UI shows pips per minute. A pace ratio of 1 means the slower window could just reach the target if its rate persisted.

## Results

Each replay covered 3,912 hourly windows from 21 December 2021 through 20 December 2026. The saved Structure control ledgers and all window outcomes matched the previous study exactly. Every retained entry used a later quote and an exact cost-adjusted 3R target.

| Feed | Structure trades / net | 3R pace trades / net | 3R hits | Higher costs | Drawdown before → after |
|---|---:|---:|---:|---:|---:|
| Exness | 17 / +2.91R | 8 / +4.07R | 0 | +3.31R | 2.40R → 1.59R |
| MetaQuotes-Demo | 15 / +0.44R | 6 / +2.60R | 1 | +1.92R | 3.61R → 2.01R |

| Later three years | Trades by year | Net | Higher costs | Qualified months |
|---|---|---:|---:|---:|
| Exness | 1, 1, 1 | −1.44R | −1.75R | 0/36 |
| MetaQuotes-Demo | 1, 1, 0 | −2.01R | −2.20R | 0/36 |

The later interval started 22 December 2023. Neither feed hit 3R there. Exness improved slightly against the later Structure result of −1.61R, and demo deteriorated from −0.54R. Peak calibration counts were one and two versus the required 100. Annual execution counts fell far below 60. All original qualification checks remain in force. These dates have been examined in prior studies, so the simulations remain exploratory. No validated return estimate exists.

## Why speed alone failed

For each baseline entry, an offline comparison examines up to 100 earlier same-broker weekdays at the same offset from the London session start. It checks whether the historical liquidation quote moved the required number of points toward the target before moving the original adverse distance to the stop, within the existing deadline. The comparison requires fresh starting quotes and continuous data. These paths do not need to contain the same setup or momentum. They are context only, excluded from both the decision and validation samples.

| Retained loss, UTC | Feed | Slower pace / required | Best R | Target first in prior 100 |
|---|---|---:|---:|---:|
| 24 Apr 2023 08:26 | Demo | 1.44× | +0.29 | 4 |
| 29 Aug 2024 07:23 | Demo | 1.38× | +0.26 | 1 |
| 29 Aug 2024 07:24 | Exness | 1.37× | +0.18 | 0 |
| 17 Jan 2025 09:21 | Exness | 1.31× | +0.87 | 1 |
| 30 Oct 2025 06:50 | Demo | 1.36× | −0.05 | 3 |

In contrast, the only recorded target hit had a pace ratio of 1.04 and the required distance was reached first in 15 of its earlier 100 windows. No historical-count cutoff was fitted to this small set. The two August 2024 rows reflect the same market episode on different feeds.

The separate December 21 reference trade was **rejected**. At 08:22:26.521 UTC its demo quote implied 19.6 pips remaining and a required 0.329 pips/min. Five-minute speed was 0.710 and ten-minute speed was 0.275. The original Structure simulation reached 3R. The example is outside both study periods and no exception was added.

## Reproduction

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --momentum
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --momentum --demo
.\.venv\Scripts\python.exe -m scripts.ai_reversal_review --momentum
```

The [Exness report](../../storage/research/market/ai-data/reversals/london-reversal-5/137b4c31bb2240aabb8237c84fbbcbc9/report.json) and [demo report](../../storage/research/market/ai-data/reversals/london-reversal-5/demo/cdf8080680d24079ad56420bbfb89e2c/report.json) include control results, all folds and file receipts. The review checks the original Structure runs and repeats entry decisions using only ticks strictly before the trigger plus the recorded break quote. The isolated observer uses `scripts.ai_reversal_live --momentum`.
