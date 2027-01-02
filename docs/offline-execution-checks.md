# Offline execution checks

Use these tools for historical comparisons. Neither tool starts a service, writes a production model, changes a book or authorizes an order. Keep original model directories and source archives read-only. Keep private results outside Git.

## India

In a research environment with the existing dependencies installed, run one venue at a time.

```sh
python -B -m scripts.india_execution_study RAW_DIRECTORY DATASET_DIRECTORY NSE
python -B -m scripts.india_execution_study RAW_DIRECTORY DATASET_DIRECTORY BSE
```

Use the original ten-stock minute and index pages and the corresponding five yearly feature archives produced by the India preparation step. Use only data cleared for model fitting. Keep the broader coverage archive out of training. The command checks the manifest, feature design, source receipts and quarantined rows before fitting. The archived feature calendar defines eligibility. The output is a diagnostic JSON report on stdout.

The frozen next-open experiment has its own definition of returns. The timer experiment uses the next minute’s close as the entry proxy and the first eligible opening print from minute 16 as the exit. Both sides include two basis points of adverse rounding plus the venue fee estimate. Missing prices stay unresolved. The outcome label uses one share and the execution book applies the cumulative cap, locks and daily limits separately.

Each fold fits the existing stable returns regressor on earlier observations. The preceding 90 calendar days provide the early stopping set, score percentile and validation book. The validation check is a development filter. Only the later test block measures performance after that choice. A top-percentile forecast must also be positive. The guarded comparison additionally requires at least 100 prior closes, no unresolved position and positive net results. The two test books carry their own cumulative losses across folds. A book with zero fills provides no estimate of trading performance.

## Forex

Call `scripts.fx_score_audit.evaluate(model, prefix, facts, run_end=run_end)` on archived decisions. Read the matching archive’s inclusive end date from its run metadata as YYYY-MM-DD. Missing dates and overlap with the decision day prevent a research pass. The decision must use BUY or SELL and a minute-aligned close. Use the Forex model returned by `scripts.ai_forward.restore(archive_root)`. Supply ordered, completed minute history for all seven peers, excluding the decision minute, and the original facts with their decision quote. Use the archive associated with that model. Segment results by model hash, training and evaluation dates, and capture window. Keep the original quote and regenerated full-session quotes separate even if identifiers coincide.

The audit retains the model’s raw veto and its own cutoff. It also records the four-pair paper contract’s decision cost in points, including two adverse points and eight cents round trip for the 0.01-lot USD-quoted simulation. This check can veto a raw pass. It cannot make a failed model eligible or estimate the realized spread at a later retest. Model returns use a separate two-risk-unit target and variable distance. The fixed-stop three-risk-unit paper outcome must be measured separately. Never forward the raw nested vote to an execution system.

## Local regression tests

```sh
python -B -m pytest -q -p no:cacheprovider research_backend/tests/test_execution_alignment.py
```
