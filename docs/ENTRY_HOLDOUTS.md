# Entry and execution holdouts

These are offline research modules. They do not configure an agent, alter a risk limit or grant order authority. Run from the repository root with the research dependencies. Keep all input files, digests, model folders and ledgers in private storage. Use a new empty output location for each experiment.

## Indian cash equities

Freeze the symbol list, calendar, source digests, selection rule, fees and test boundary before scoring. Call `scripts.india_train.regular_sessions` for each verified monthly packet and retain its counters and quarantines. Build a separate dictionary per venue, keyed by (ISO date, symbol), rejecting duplicate keys. Supply the entire expected calendar and universe, including missing sessions and names.

```python
from scripts.india_entry_study import study

result = study(venue, days, tape, "2026-07-01", symbols=names, slips=(2, 5))
```

Include at least 20 preceding sessions for warmup. Each session has 360 one-minute rows from 09:15 IST, with minute index, open, high, low, close in paise and traded volume. No invented prints. Missing sessions clear history for that name. The first unpriced minute ends that day's eligibility. A fully unpriced test period fails. Check expected, missing and priced counts even on a successful run.

The reference uses affordable decision slots. The prior quality screen also has a one-choice comparator, `first_screen`. The two research entries look for a recovery above opening support or a pullback through rising volume-weighted average price. They use completed bars, same-time historical participation and estimated room after trading costs. The combined arm ranks simultaneous signals only. Each single-choice book gets at most one opportunity a day even when it fails to fill. Compare net per fill, totals, costs and unresolved exposures separately for each venue and slippage assumption. Never pool overlapping arms.

## Forex tick replay

Supply a private directory of monthly Raw Spread ZIP files and an independently retained mapping from ZIP filename to SHA-256. Use all four supported USD-quoted pairs. The loader verifies member identity and timestamp precision, then reports missing weekdays and incomplete sessions. Entire-session coverage is a retrospective exclusion and cannot serve as a real-time signal.

```python
from scripts import execution_learning as ml, execution_validation as ev
from scripts import fx_retest_learning as fx
from scripts.fx_archive_study import month_rows

development = []
coverage = {}
for i in range(1, 7):
    rows, days = month_rows(folder, f"2025-{i:02}", receipts)
    development.extend(rows[250])
    coverage.update(days)
metadata = ml.fit(output, "FX", development, fx.FEATURES, "2025-06-01", "2025-07-01")
```

Freeze the code, coverage, manifest and both model hashes. Protect these artifacts against changes before and after scoring. Use a chronological range strictly after training and validation. A model validated through September 2026 can only score the final three months of this example.

```python
from collections import defaultdict

ledgers = defaultdict(list)
for index in range(6, 24):
    month = f"{2025 + index // 12}-{index % 12 + 1:02}"
    runs, days = month_rows(folder, month, receipts, (250, 500, 1000))
    coverage.update(days)
    for delay, events in runs.items():
        stats, fills = ev.compare(output, "FX", events, fx.FEATURES)
        for arm, trades in fills.items():
            ledgers[delay, arm].extend(trades)
totals = {k: ev.summary(ts, ledgers[k[0], "reference"]) for k, ts in ledgers.items()}
```

Label this archive experiment **strict reservation and fill**. The reader enforces the fixed spread budget at both stages. Direct legacy calls to `fx.events` retain their prior default. Decision quality gates the screen and model. All arms use the same underlying execution simulation. Recompute drawdown across the time-ordered ledger in cents. Stops can slip beyond the nominal distance. These pair-level books do not simulate portfolio funding or guarantee executable broker prices.

Run `python -m pytest -q research_backend/tests/test_entry_holdouts.py` for synthetic regressions. A historical loss or inconclusive sample provides no basis to activate either market. Future changes require fresh evaluation data.
