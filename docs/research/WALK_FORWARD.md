# Walk-forward model review · 20 December 2026

**None passed all three test years.** The isolated walk-forward run retained every test window. No live orders were submitted and the existing standard models were left in place.

## History and evaluation

The local Exness inventory spans 20 December 2021 to 19 December 2026 and contains 794,769,985 ticks across seven currency pairs and two metals. Rebuilding without the earlier training subsample produced 8,337,053 candidate rows before eligibility and cross-instrument data checks. The 1,095 out-of-sample days run from 21 December 2023 through 19 December 2026. Calendar windows span 30 or 31 days. They never overlap within a pass. No outcome extending beyond a training boundary can inform its fit. Each model sees only prior dates, but some dates have already been reviewed in earlier experiments. The second pass is an exploratory comparison on the same archive.

**Quarterly.** Twelve quarterly refits per market compare fixed and protected native models, robust regression and a win-probability model. An expanding training sample keeps complete minute groups when limiting training to approximately 120,000 setups. The next 90 days calibrate scores. The trailing 365 days select a model, trading profile and entry threshold at the start of each test window. No parameter selection uses returns from that window. Each market has 48 fitted trees or ensembles across all refits.

**Daily.** Two rolling conditional estimates per observed setup day use the preceding 63 and 252 calendar days. Each model estimates fixed and protected trade outcomes within setup, trend, symbol and session groups. Every observed day has one vote per group. Estimates shrink toward zero and include a penalty for uncertainty. Current quotes determine the cost hurdle. All forecasts for day D exclude outcomes from D onward. The same trailing annual selection and evaluation boundaries apply. Daily fit counts include warm-up and describe rolling statistical updates, not thousands of independent experiments.

**Qualification.** Each simulated window takes the candidate with the strongest prior-year evidence. A separate diagnostic record shows the candidate even if it failed. Qualification needs at least 60 priced trades across 36 dates, at least eight in each quarter, three positive quarters and no unpriced exits. Stress profit, profit without the best quarter and the daily uncertainty bound must each cover drawdown. Each of the three annual test blocks must also pass. The cumulative maximum realized drawdown must stay within 10R. The schedule stops if all three markets qualify together at the same frequency. Because exposure and weekly loss limits carry across windows, the qualified ledger is replayed separately.

## Outcomes in units of initial risk

| Refit | Market | Diagnostic net R | Diagnostic drawdown R | Qualified windows | Qualified trades | Qualified net R | Higher-cost R | Qualified drawdown R |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Daily | Gold | −26.86 | 27.60 | 4 | 48 | +1.53 | +1.14 | 5.35 |
| Daily | Silver | +2.21 | 4.13 | 4 | 8 | −1.64 | −1.67 | 2.00 |
| Daily | Forex | −2.57 | 2.57 | 0 | 0 | — | — | — |
| Quarterly | Gold | −21.37 | 41.09 | 0 | 0 | — | — | — |
| Quarterly | Silver | −34.31 | 38.91 | 0 | 0 | — | — | — |
| Quarterly | Forex | −14.83 | 25.01 | 0 | 0 | — | — | — |

Gold's qualified gains were confined to the last test year. Silver had just eight qualified trades and its positive diagnostic outcome included unqualified windows. Forex did not qualify for a single window. The quarterly diagnostic ledger excludes three unpriced silver outcomes and seven unpriced Forex outcomes from net R. There were no unpriced qualified trades.

The target is 2R after modeled costs. Recorded bid/ask prices include spread. [Exness Standard](https://www.exness.com/standard-accounts/) has zero trading commission in the simulation. Each fill assumes one adverse price increment, 0.01 on gold, 0.001 on silver and USDJPY or 0.00001 on other currency pairs. The planned holding period must fit before 19:55 UTC on metals and 20:45 UTC on Forex, avoiding overnight swap. The stress scenario doubles slippage and adds USD 3.50 per lot per side to the same fills. Historical execution latency, depth and account-specific invoices are unavailable.

## Reproduction and scheduling

Run `.venv/Scripts/python.exe -m scripts.ai_walk_forward` to process the current archive. Use `--resume` after interruption on the same inventory. The CLI shares the data lease with archive sync and other training. The active loop reprocesses a rolling archive after new data arrives for all instruments. Repeated runs on unchanged history would give the same deterministic test and no new evidence. Test dates across runs overlap.

The recorded directory under `storage/research/market/ai-data/walk-forward` is `e86ec01ea0624627a3db499f2949dd4a`. See `summary.json`, `daily/validated/review.csv`, `daily/diagnostic/review.csv` and `diagnostic/review.csv`. The quarterly qualified CSV contains only column headers. The audit reconciled 1,786 priced ledger records including repeats across ledgers against source quote times, executable entries, 2R levels, costs, exit P&L and window eligibility.
