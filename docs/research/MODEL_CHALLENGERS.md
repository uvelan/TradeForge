# Forex and metals model experiments

The four experiments share the verified Exness archive, 2R target, fees, risk limits and walk-forward evaluator used by the AI Data Center. Each has a separate output folder. They leave the training pointer and the models used for [diagnostic paper trading](LIVE_MODEL_PAPER.md) unchanged.

## What changes during training

The first experiment trains gross return models and subtracts the observed spread, normal slippage and the incremental stress charge when ranking opportunities. The four learners compare the full feature set with a smaller pooled set, each with fixed and protected exits. Setups sharing a symbol, minute, direction and timeframe split their training weight. Busy hours have less weight per setup. Missing exits receive a loss of 1R when fitting. Missing exits in evaluation remain unpriced and disqualify a result.

The second experiment uses two learners, fixed and protected. Both use the same cost rules with additional timing features. These include the change between the last close and the opening quote, previous-minute activity, changes in spread, recent gaps, session direction and the same half-hour's returns from prior days. No later quotes in the open minute enter the prediction.

## How to interpret a run

Each market has 12 quarterly refits and 36 chronological monthly decisions. Each refit separates model training, a 90-day early stopping period and a 365-day selection period. The selection window rolls monthly. Only a winner passing the earlier checks contributes to the qualified series. The diagnostic series shows what would have happened if even rejected winners had entered.

The unchanged evaluator checks each of three years. Each requires at least 60 priced trades on 36 days, eight per quarter, three profitable quarters, zero unpriced exits, and positive scores after the existing stress, uncertainty, best-period removal and drawdown penalties. Maximum drawdown is 10R across the entire qualified series. A run passes only when all three markets pass together. Performance from overlapping historical runs is exploratory. Repeated windows are correlated and do not establish independent forward success.

## Chart experiments

The chart learner uses the same completed candles, momentum, structure, retest and opening-price checks as the paper agent. It intersects those events with cost-admissible signals from the existing twelve families. The direct retest learner instead takes the confirmed retest as its own entry pattern. Both learn from the selected charts, the price area type and width, time to rejection, distance from the midpoint and strength of the earlier move. The direct experiment chooses the strongest normalized momentum if two paths share an entry. It applies the original spread, costs, peer, coverage and session filters.

Historical examples use the decision minute's opening bid and ask. A new forward test must separately verify subsequent executable ticks. Neither experiment treats the incomplete current candle as confirmation. A short training or calibration sample skips the fold. Neither can promote a model or send orders.

Run the individual studies with `python -m scripts.ai_challenger --charts` and `python -m scripts.ai_challenger --retests` in the project environment. Their summaries are under `ai_chart_fit` and `ai_retest_fit` in the challengers directory.

## Local controls

Run with the project virtual environment from the repository root.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_challenger --watch
```

The watcher uses the AI Data Center's existing retraining toggle. Pausing prevents future studies. An active study can finish. The watcher follows the complete walk-forward setup inventory and skips a completed experiment until all nine instruments have newer quotes. The archive writer lock serializes training and archive refresh. The watcher stops on a completed pass. The AI Data Center API and daily sync must keep running to provide new data. These local processes do not automatically start after a reboot.

Under `storage/research/market/ai-data/challengers`, inspect `watch.json` for the latest state. The `ai_cost_fit` and `ai_timing_fit` directories each have a `current.json` summary. Run directories contain frozen source inventory, fitted heads, checksums, selection trials and separate diagnostic and qualified review CSVs. Paper monitoring uses the original model run and a separate ledger.
