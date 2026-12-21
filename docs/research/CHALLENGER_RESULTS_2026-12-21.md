# Model validation review · 21 December 2026

None of the four challengers passed. The paper session kept the frozen v6 run `fabe03f3912646c49360fbf5f3e34928`. No new model was activated.

The [two experiments](MODEL_CHALLENGERS.md) produced 216 fitted models and 2,880 validation checks on one rolling archive ending 20 December 2026. The 36 monthly test windows cover 22 December 2023 through 20 December 2026. These windows overlap earlier research and do not provide independent confirmation. R is the planned risk per simulated trade.

## Qualified trades

Only months that passed the preceding selection checks contribute here. Every year has to pass. The overall peak-to-trough drawdown limit is 10R.

| Model | Method | Qualified months | Priced trades | Net R | Higher-cost R | Drawdown R |
|---|---|---:|---:|---:|---:|---:|
| Gold | Cost | 11/36 | 148 | −12.63 | −14.39 | 16.26 |
| Gold | Timing | 17/36 | 181 | +0.69 | −1.31 | 12.62 |
| Silver | Both | 0/36 each | 0 | — | — | — |
| Forex | Both | 0/36 each | 0 | — | — | — |

Gold's timing model produced 85, 45 and 51 priced trades in successive years. The final two years fell short of the minimum 60 trades. The first year lost 5.97R. Silver and Forex had no qualified trades. That leaves no basis to estimate their performance in the qualified portfolio.

## Diagnostic simulations

These simulations include trades that failed earlier qualification. They help diagnose costs, missing exits and loss concentration. They cannot authorize deployment.

| Model | Method | Priced | Unpriced | Net R | Higher-cost R | Drawdown R |
|---|---|---:|---:|---:|---:|---:|
| Gold | Cost | 479 | 1 | −13.48 | −19.30 | 30.69 |
| Gold | Timing | 442 | 0 | +8.83 | +3.82 | 16.76 |
| Silver | Cost | 264 | 2 | −16.23 | −17.88 | 25.92 |
| Silver | Timing | 199 | 1 | −9.90 | −10.97 | 16.93 |
| Forex | Cost | 855 | 3 | +43.94 | +11.00 | 21.35 |
| Forex | Timing | 896 | 6 | −44.10 | −77.90 | 59.09 |

Both runs were checked against saved model and trade file checksums. Recomputing the metrics from the ledgers reproduced the recorded results. The cost run is `e0cfe2e9a0d54f08a47886e76e2b3072`. The timing run is `ac27241a73874085b11dc194cc1196f7`. Subsequent runs require newer verified quotes for every instrument.

## Three-chart experiments

The additional studies used the same rolling archive and validation rules. They produced 96 fits and 1,416 checks. No month qualified in any market. These results below include rejected signals for diagnosis only.

| Market | Entry method | Examples | Fits | Priced trades | Net R | Higher-cost R | Drawdown R |
|---|---|---:|---:|---:|---:|---:|---:|
| Gold | Aligned pattern | 10,931 | 24 | 185 | +4.40 | +1.47 | 10.24 |
| Gold | Direct retest | 12,237 | 24 | 47 | −7.59 | −8.16 | 8.12 |
| Silver | Aligned pattern | 1,774 | 0 | 0 | — | — | — |
| Silver | Direct retest | 2,069 | 0 | 0 | — | — | — |
| Forex | Aligned pattern | 27,683 | 24 | 15 | −7.37 | −8.02 | 7.50 |
| Forex | Direct retest | 31,940 | 24 | 15 | −3.71 | −4.19 | 4.28 |

The earlier silver history was sparse. Across the 12 scheduled refits the largest training and 90-day calibration samples were 63 and 16 rows for aligned patterns, and 84 and 23 for direct retests. Both samples must have at least 100 rows in the same fold. Later rows cannot be moved into earlier time windows. The positive gold diagnostic exceeded the 10R drawdown limit and had no qualifying month.

The aligned run is `5cb68f785e4a4197bcf9c5ed745a6f8a`. The direct run is `7986d05fd2294fc9b87c5601e50b8da0`. A separate 18 December replay on MetaQuotes-Demo with the frozen v6 models found 88 actionable chart paths. Of 43 model decisions after the signal and cost checks, all fell below their original cutoffs. The replay used opening quotes and was isolated from the paper book.
