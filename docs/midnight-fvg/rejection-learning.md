# Midnight rejected setup review

[Latest MT5 AUDUSD investigation and six comparisons](#mt5-audusd-forecast-review)

## 17 December 2026 · New York time

No missed qualifying trade was found in the available captures. MT5 and Exness each recorded the same two GBPUSD range-reversal shorts and no AUDUSD decisions. Both short signals conflicted with bullish H1 direction, missed the volume threshold and failed displacement. Neither created an order. Dukascopy had no verified receipt for the day.

| MT5 time | Entry / stop / target | Volume / trailing median | Isolated execution replay | Price path if the limit were left standing |
|---|---|---|---|---|
| 04:36 | 1.27844 / 1.27906 / 1.27720 | 520 / 549 | Stale quote at 04:36:05.876, no fill | Bid reached entry at 04:39:14.600. Ask reached the stop first at 04:43:54.571. |
| 04:51 | 1.27860 / 1.27927 / 1.27726 | 401 / 492.5 | Stale quote at 04:51:26.832, no fill | Highest bid was 1.27852, 0.8 pip short by 05:00. |

The first row's stop is a price-level observation only. Neither row has realized or simulated trade P&L. The five-second quote-age limit still applies when the broker connection is healthy.

On Exness, the prior daily low and first four-hour low lacked complete data. The later four-hour low had already been touched or was inside the range. Neither signal had an eligible target. The first entry was touched later at 04:39:22.063 and the second missed by 0.6 pip. No MT5 levels were substituted.

The audit rebuilt 60 decision times per symbol and broker from 02:00 through 04:57. All four sessions were complete from midnight to 05:00. The 76 M3 gaps across feeds included overlapping observations. Every adaptive, pivot and forward decision matched the recorded ledger. No additional decision was found. This check covers the registered discovery paths and available quotes only.

## Reproduce the audit

```powershell
.\.venv\Scripts\python.exe -m scripts.midnight_rejection_audit --through 2026-12-17
```

The command reads local research receipts and writes `storage/runtime/midnight-rejection-audit/YYYY-MM-DD.reach.json`. It verifies the registered studies, historical ledger and observations, forward receipts, tick partitions and original calendar digest. Each run rebuilds the model through the requested completed NY date. A missing broker receipt is listed under `unavailable`. A changed input fails verification. Preserve each original calendar in its broker history directory for repeatable audits.

Each decision sees only completed minutes and ticks available at the cutoff. The isolated order replay uses a copy of a rejected signal with a valid plan and no veto outside bias, volume and displacement. It preserves the simulator's latency, sizing, quote expiry, spread, calendar, thesis and exit checks. It tests one order at a time, so it cannot establish portfolio eligibility. The independent price path ignores cancellations and uses bid for short entry and ask for short exit, reversed for longs. Prices in JSON are integer points of 0.00001 and timestamps are Unix seconds for decisions and milliseconds for ticks.

## Research learner

The registered continuation model supplies the baseline. This audit compares it with the previous research learner and a revised probability estimate. All three use identical scoring days. Each day contributes one unit per broker and pair, with setup losses averaged within that day. Predictions precede all label updates for that day. The screenshot reference session stays excluded. There is no order interface or automatic promotion.

- **Touch** measures an executable-side retest within three minutes before a stale or wide quote under the existing continuation label.
- **Continuation** measures a subsequent half-risk move within the existing 15-minute horizon, conditional on a usable touch. Untouched entries contribute no continuation label.
- **Execution** is recorded separately. A late touch, cancellation or price-only outcome never becomes trading P&L or a win label.

## Why the previous correction struggled

The old learner fitted a linear correction to errors on rejected setups. After its initial warmup, any cumulative error advantage could switch the entire correction on. A small reversal turned it off. The five weaker combinations switched four to eight times over their histories. MT5 GBPUSD switched once. Sparse evidence made the switch particularly sensitive to individual outcomes.

Distance was expressed as a fraction of stop risk. That treats a 2-point gap on a 20-point stop and a 10-point gap on a 100-point stop alike. On pre-2026 scored setups within two points, 32 of 42 retested in time. The baseline estimated 39.1% on average, the old learner 44.5% and the revision 55.7%. These small samples still show underprediction. For MT5 AUDUSD, the old learner also overestimated retests 10–19 points away, predicting 20.7% against 15.5% observed in 97 setups.

## Earlier quote-count learner

A regularized logistic model uses log distance in points, log trailing quote count, relative distance, quote age and spread relative to risk. Distance and tick count retain the original caps at one risk unit and 120 quotes. Each broker and pair has its own fit using prior verified market observations from the same population as the baseline. These price labels grant no trading permissions. The fit requires 20 earlier sessions. Insufficient data or nonconvergence leaves the baseline in place.

The blend is estimated from earlier scored rejection days. For the forecast difference `d = candidate - baseline` and observed error `e = outcome - baseline`, its weight is `clip(sum(mean_day(d * e)) / (1 + sum(mean_day(d²))), 0, 1)`. This shrinks the correction toward zero when evidence is weak. The original 20-day rejection warmup remains. The continuation estimate stays at the registered baseline because the previous correction lacked consistent evidence of improvement. AUDUSD on Exness and Dukascopy has no scored continuation days after warmup.

## Earlier walk-forward results

The development period ended December 31, 2025. Model settings stayed fixed during the 2026 comparison. The fitted weights continued to learn from earlier days only. The earlier audit included 2026 in aggregate, so this chronological check is exploratory. Historical inputs end August 31 for Dukascopy and December 16 for MT5 and Exness. The 1,677 eligible historical observations and the two December 17 MT5 observations are reported separately.

Each cell below is the daily mean Brier score for a timely entry touch. Lower is better. The previous learner's scores matched the original report exactly.

| Broker | Pair | All scored days | Baseline | Previous | Revised | 2026 days | 2026 baseline | 2026 previous | 2026 revised |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MT5 | GBPUSD | 285 | 0.14378 | 0.14209 | 0.13109 | 58 | 0.18090 | 0.17199 | 0.16644 |
| Exness | GBPUSD | 162 | 0.13052 | 0.13189 | 0.12874 | 35 | 0.07754 | 0.07754 | 0.07291 |
| Dukascopy | GBPUSD | 137 | 0.10088 | 0.10289 | 0.10023 | 20 | 0.06987 | 0.07037 | 0.06479 |
| MT5 | AUDUSD | 269 | 0.14140 | 0.14583 | 0.13827 | 61 | 0.13254 | 0.14364 | 0.13563 |
| Exness | AUDUSD | 138 | 0.07226 | 0.07270 | 0.07158 | 18 | 0.01052 | 0.01052 | 0.01207 |
| Dukascopy | AUDUSD | 111 | 0.06728 | 0.06897 | 0.06748 | 15 | 0.09452 | 0.09452 | 0.09453 |
| Weighted mean | Both | 1,102 | 0.11925 | 0.12057 | 0.11480 | 207 | 0.11737 | 0.11819 | 0.11309 |

Broker sessions can overlap. The 207 scored broker-pair days represent 284 setup observations and fewer independent market days. The revised learner improved on the previous one across full history for all six combinations, and in four of six during 2026. Against the registered baseline it improved in five of six across full history and only the three GBPUSD comparisons during 2026.

AUDUSD remains a concern. During 2026 the MT5 estimate averaged 28.7% across 88 setups, with 18.2% observed. Exness had no timely touches in 24 setups, and Dukascopy had two in 16. Keep the learner research-only. The 17 December replay estimated 27.2% and 13.0% for the two MT5 entries. Both went untouched inside the label horizon. These were retrospective estimates. No change was made to trade admission, risk limits, paper execution or registered training ledgers.

## AUDUSD liquidity and execution audit

The audit verified 6,869 archived market observations against the registered quote manifests and partition hashes. Every three-minute touch label matched the tick replay. Only the 1,677 eligible rejected setups enter the rejection comparison, with the existing warmup and date exclusions. December 17 is separate. This study was designed after earlier 2026 scores were visible, so 2026 is a chronological replay of previously inspected data.

The earlier learner counted ticks over one minute, capped at 120. More ticks did not consistently mean more price movement. On MT5 AUDUSD the median count of executable-side price changes over three minutes rose from 162 in the development sample to 265.5 in 2026. The median root sum of squared tick changes stayed near 19 points. The earlier forecast assigned too much probability to a timely retest.

For AUDUSD, the updated model uses the actual distance to the limit in points, seconds with quotes, executable-side price movement and count of gaps over five seconds in the trailing three minutes. It keeps quote age, spread relative to risk and normalized distance. Buys use ask and sells use bid. Each model sees only its broker and pair. The same daily weighting, prior-only training and baseline blend apply. The GBPUSD forecast and continuation models are unchanged. A trial that gave recent days extra weight made the pre-2026 comparison worse on MT5 and Exness, so it was excluded.

### What blocked the 2026 AUDUSD setups

| Broker | Setups | Timely touch | Stale first | Spread first | No touch or veto | Touched despite veto | Bid alone reached buy limit |
|---|---:|---:|---:|---:|---:|---:|---:|
| MT5 | 88 | 16 | 53 | 1 | 18 | 15 | 3 |
| Exness | 24 | 0 | 24 | 0 | 0 | 5 | 3 |
| Dukascopy | 16 | 2 | 7 | 7 | 0 | 5 | 1 |

The four first-event columns partition the setups. The final two columns are additional diagnostics. A spread or age failure takes precedence over a simultaneous touch. A gap can exceed five seconds before the horizon ends even when there is no subsequent tick. An available broker heartbeat cannot extend quote life. These are market labels for rejected setups, so no order was submitted.

The historical control ledger separately recorded 86 simulated AUDUSD orders across the three feeds. Of those, 60 were cancelled for stale quotes, seven for spreads and 19 closed after filling. Fifteen of the 19 exited on thesis invalidation. The 2026 subset had 18 orders, with 12 stale cancellations, one spread cancellation and five thesis exits. No order or exit was changed.

### Matched retest Brier scores

Lower is better. Each scored broker-pair day has equal weight. The earlier quote-count learner is the immediate comparator. In the latest report, `before_liquidity` holds the quote-count metrics and `before_reach` holds the liquidity results below. Within each, `existing` is the registered baseline and `adaptive` is the research prediction. The `previous` field retains the older ridge comparator. `tick_audit` contains the separate quote diagnostics and simulated order counts.

| Broker | Pair | Full history before → after | 2026 days | 2026 baseline | 2026 before → after |
|---|---|---:|---:|---:|---:|
| MT5 | AUDUSD | 0.13827 → 0.13693 | 61 | 0.13254 | 0.13563 → 0.13746 |
| Exness | AUDUSD | 0.07158 → 0.06988 | 18 | 0.01052 | 0.01207 → 0.00984 |
| Dukascopy | AUDUSD | 0.06748 → 0.06717 | 15 | 0.09452 | 0.09453 → 0.09229 |
| MT5 | GBPUSD | 0.13109 → 0.13109 | 58 | 0.18090 | 0.16644 → 0.16644 |
| Exness | GBPUSD | 0.12874 → 0.12874 | 35 | 0.07754 | 0.07291 → 0.07291 |
| Dukascopy | GBPUSD | 0.10023 → 0.10023 | 20 | 0.06987 | 0.06479 → 0.06479 |

AUDUSD improved across all 518 historical broker-pair days combined from 0.10534 to 0.10412. The 94 days in 2026 worsened from 0.10541 to 0.10581. MT5 dominated the 2026 score. Its average forecast fell from 28.7% to 26.2%, while only 18.2% of setups touched. Its 43 single-setup days worsened from 0.14461 to 0.14983. Its 18 multiple-setup days improved from 0.11416 to 0.10791. Weighting individual setups would obscure this problem.

Keep the change in research. No admission, calendar, sizing, quote freshness, stop, target, thesis, portfolio or live execution rule was changed. The December 17 MT5 and Exness session replays were unchanged. No verified December 17 Dukascopy capture was available. No claim about profitability follows from the forecast scores.

## MT5 AUDUSD forecast review

**Keep the registered baseline.** This research update changes the estimated probability of a usable retest on MT5 AUDUSD only. All six combinations were replayed. For the five controls, the full metrics matched the previous report exactly. The continuation scores, trading decisions, order outcomes and registered risk rules were unchanged.

### Why the learner struggled

The association between uninterrupted quotes and a timely retest weakened. In the scored pre-2026 sample, 11 of 28 setups with no gap over five seconds in the prior three minutes retested in time. In 2026 only 5 of 28 did. The earlier learner predicted 35.3% on these 28 setups. That was nearly twice the observed 17.9%. The 60 setups with a recent gap had an almost identical observed rate of 18.3%. A busy three minutes was a poor signal of how far the executable side would move before a veto.

### Change and validation

At each cutoff, measure 20 completed, nonoverlapping three-minute windows in the preceding hour. In each window, start at the last quote available at the opening. Measure the maximum ask decline for a buy or bid increase for a sell. Reject stale or wide opening quotes and stop at the first freshness or spread failure. Invalid windows contribute zero. The features are the fraction reaching the current entry distance and the mean movement toward entry in points. No setup outcome from the current day enters model fitting.

The unrestricted model improved pre-2026 results but raised errors in 2026. The final model uses the lower of the previous and unrestricted estimates. A second correction discounts past errors with a 20-scored-day half-life. It reduces odds when prior overprediction exceeds a noise allowance, with a maximum reduction of half the capped odds. The correction sees a day's labels only after all forecasts for that day. The implementation and diagnostics are research-only.

| MT5 AUDUSD step | 2026 Brier score |
|---|---:|
| Registered baseline | 0.13254 |
| Earlier liquidity learner | 0.13746 |
| Unrestricted preceding-hour model | 0.14528 |
| Downward cap | 0.13635 |
| Cap plus overprediction correction | 0.13629 |

Of 88 setups, the update lowered 59 forecasts, including 11 with a further correction. Average predicted probability fell from 26.2% to 24.2%. Just 16 setups retested in time (18.2%). On 43 single-setup days, error rose from 0.14983 to 0.15107. On 18 multiple-setup days it fell from 0.10791 to 0.10098. Setup count is used only for after-the-fact diagnostics.

| Feed | Pair | 2026 scored days | Earlier learner | Updated learner | Registered baseline |
|---|---|---:|---:|---:|---:|
| MT5 | AUDUSD | 61 | 0.13746 | 0.13629 | 0.13254 |
| Exness | AUDUSD | 18 | 0.00984 | 0.00984 | 0.01052 |
| Dukascopy | AUDUSD | 15 | 0.09229 | 0.09229 | 0.09452 |
| MT5 | GBPUSD | 58 | 0.16644 | 0.16644 | 0.18090 |
| Exness | GBPUSD | 35 | 0.07291 | 0.07291 | 0.07754 |
| Dukascopy | GBPUSD | 20 | 0.06479 | 0.06479 | 0.06987 |

Lower Brier scores are better. The full 269-day MT5 AUDUSD result improved from 0.13693 to 0.13491. The 2026 paired difference was −0.00118. Its descriptive 95% interval spanned −0.00717 to +0.00569, resampling the 38 observed ISO weeks with replacement 10,000 times using NumPy seed 17 and averaging the daily differences within each resample. The interval includes zero. The correction was developed after reviewing 2026 errors, so prospective confirmation is still needed. Historical Dukascopy coverage ends August 31. December 17 had no AUDUSD setup on MT5 or Exness and no verified Dukascopy receipt.

The report stores the earlier scores under `before_reach`, the final scores under `metrics` and paired MT5 AUDUSD predictions under `mt5_audusd`. The audit can be reproduced with the command above. No improvement in actual trading profitability was measured.
