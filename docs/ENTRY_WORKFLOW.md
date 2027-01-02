# Offline entry workflow

The workflow runs a single isolated historical venue end to end. It trains component models, saves and reloads verified artifacts, replays independent test data, checks rejected decisions and realized trades, and writes a receipt. It has no trading authority. A successful receipt means that the ledger passed its checks. It says nothing about profitability.

## Run

Use the research environment from the repository root with local copies of the input archives. Freeze the JSON files, archive digests and source revision before evaluation. Supply independently recorded SHA-256 values and a new output directory per run. Use separate commands for FX, NSE and BSE. No service, live account, database or broker terminal is needed.

```powershell
python -B -m scripts.entry_workflow $training $trainingHash $holdout $holdoutHash $output
```

The command refuses a pre-existing output directory. It writes `models/`, `fit.json`, `holdout.json`, `audit.json` and finally `receipt.json`. Do not consume partial output from a failed run. An incomplete book retains the exposure record and exits with code 2. For separate training and frozen replay use the three entry points below. The first prints the manifest digest.

```powershell
python -B -m scripts.entry_pipeline fit $training $trainingHash $models $fitReport
python -B -m scripts.entry_pipeline evaluate $holdout $holdoutHash $models $holdoutReport --model-digest $manifestHash
python -B -m scripts.entry_audit $holdoutReport $auditReport $models
```

Keep datasets, input manifests, models and outputs private. Hashes detect changes relative to a trusted record. They do not verify provider provenance. For a full replay compare the final receipt with the recorded results and independently check archive identity.

## Compatibility and audit

Refit older artifacts with the original training inputs. The `entry-components-v2` manifest binds the cash control cohort to its symbol and instrument mapping. The command checks the mapping again when evaluating a larger universe. Forex forecasts require the strict reservation and fill policy. A revised replay of an earlier holdout remains a repeat observation.

The audit compares raw cash prices and exit times across shared executions at 2 and 5 bps. It checks unresolved entry prices, forbids paired estimates for incomplete comparisons, and reconciles the observed sessions with the declared cohort. Forex decisions retain the first tick and the outcome of each delay scenario so that the audit can independently reconstruct cancellations, cooldowns, attempt limits and win locks. It recomputes performance and comparison statistics from the ledgers. Independently verify the receipt hashes before relying on a saved report. The audit alone cannot detect a consistently rewritten archive and ledger.

## Input contract

Each UTF-8 JSON file identifies one venue, an ordered list of consecutive months, the first validation date and first test date. Validation and test boundaries must agree between the two files. The test boundary must be the first of a month. Training excludes all test months. Evaluation never fits a model.

| Field | Required value |
| --- | --- |
| venue | FX, NSE or BSE |
| months | Array of unique consecutive YYYY-MM strings |
| validation, test | Canonical YYYY-MM-DD strings |
| FX root | Local directory of the four monthly Raw Spread ZIPs |
| FX receipts | Mapping from every expected ZIP filename to its frozen SHA-256 digest |
| India symbols | Symbol to unique ISIN, retaining missing listings |
| India control | List of original development symbols for the narrow comparator |
| India dates | Full expected ISO session dates, including missing and warmup dates |
| India pages | Month to ISIN to an object with path and sha256, or explicit null for known missing pages |

FX uses the naming and price units from [Entry holdouts](ENTRY_HOLDOUTS.md). For example the January EURUSD filename is `Exness_EURUSD_Raw_Spread_2022_01.zip`. The monthly India gzip JSON filename is `NSE-<ISIN>-7.json.gz` for July. Store separate years in different directories. Use the original Upstox monthly success payload under its dated path. The archived calendar and membership remain caller inputs. Include at least 20 warmup sessions before NSE scoring. Never drop missing symbol-days from the denominator.

## Decisions and limits

- Gross and execution cost are separate XGBoost regressions conditional on a priced opportunity before daily book locks. Cash targets are paise for one share at 2 bps per side. The absolute cap applies to training fills. Actual simulations also include cumulative losses. The 5 bps scenario stresses the original decisions.
- FX uses USD cents for a micro-lot. It also estimates fill probability and the conditional probability of a net loss beyond the nominal stop plus adverse exit and fees. The five-minute quote window ends at the first decision tick. A range, countertrend or shock veto cannot authorize a setup that failed the existing quality screen. The overrun measure describes losses and does not imply guaranteed stop execution.
- NSE starts with the earlier rising-VWAP pullback and checks persistence over two earlier windows. BSE preserves simultaneous leave-one-out peer recovery and checks wick size and recovery position. A rejection consumes the daily choice. The original cohort and expanded cohort are simulated separately. Peer support and warmup availability are recorded for both.
- Net value is predicted gross minus estimated costs, multiplied by predicted fill probability for FX. Selection requires positive value and the validation 99th percentile, with a further 75th percentile overrun cap for FX. Cutoffs use all validation slots before structure checks. Ties pass. The selected proportion need not be 1%. An empty selection must stay empty.
- The audit recomputes candidates from their recorded feature vectors and frozen models. It checks score, reason, expenses and ledger identities. It reports forecast errors on **reference fills**, which are a selected subset. Replaying the raw archives is the independent check of feature construction. Pay attention to missing dates, unresolved positions and empty denominators before interpreting [paired comparisons](GROSS_ENTRY_STUDIES.md).

Run `python -m pytest -q research_backend/tests/test_entry_pipeline.py` for synthetic round trips, changed input rejection, quote timing, caps, peer support, forecast integrity and stress execution.
