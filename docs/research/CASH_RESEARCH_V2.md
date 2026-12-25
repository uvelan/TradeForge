# Local research workflows

## Read saved evidence

Open **Agents → Cash lab**. Filter the latest 200 receipts by date, provider or ID, or open an older full ID. The run link carries a venue and immutable run ID. The journal pages 50 decisions at a time. Drift and comparison statistics cover the full report. **Use as baseline** retains the first report while you open a second one. Change venue or provider to clear the comparison.

The comparison checks feed, horizon, dated tariff, version, session identities, universe, window and risk settings. Revisions that are blocked, null amounts, missing tariff evidence, missing dispersion or fewer than 20 priced trades withhold the delta. Dispersion is the sample standard deviation of net outcomes multiplied by the square root of the trade count. It is descriptive and assumes independent outcomes. The drift display uses the first 20 priced outcomes as a baseline, a rolling 20, a 100-paise mean decline, three consecutive breaches and a 20-observation cooldown. Rejections and unpriced executions have separate counts. An alert gives no permission to change a model or an order.

## Register and replay

Use the FastAPI models in `research_backend/app/markets/research_experiments.py`. The executable example in `research_backend/tests/test_research_integration.py` builds both directions, limits, protocol, exact quotes and cost settings. Use the application canonical digest function on fully validated model values.

1. Register at `POST /api/markets/research-lab/experiments/register`. Supply one synthetic strategy variant, one decision clock, the opportunity panel, and the digest of the entire tapes object. The strategy digest commits the rule, limits, requests in order and tape digest. The cost digest commits each dated tariff.
2. Replay once at `POST /api/markets/research-lab/experiments/{id}/replay` with the same spec and tapes. Limit the batch to 12 requests and 220 total quote updates. A mismatched tape is rejected before sealing. A sealed period cannot be reused, including after interrupted evaluation.
3. Enter the trial ID in **Synthetic execution journal** or use `GET /api/markets/research-lab/experiments/{id}`. Inspect balances, reserves, locks, fees, reasons and fill prices. Unresolved exposure remains reserved. A registered synthetic tape is a reproducibility fixture. It cannot establish an independent holdout.

## Jobs, models and controls

Only an already enabled routine with an explicit research provider uses v2 intent reconciliation. The existing scheduler retains its own owner, lease and claim. The local receipt records publication once. It does not prove a desktop notification was received. Recent jobs appear in the lab. No schedule is enabled by viewing the lab.

Build a dated panel with `scripts.research_panel.panel`. Run `compare` with the study's position limit. The optional isolated worker accepts panel JSON on standard input. It compares native decisions, no action, the training mean, a training-only linear fit and Qlib with LightGBM. Predictions and losses here use paise. Selected unknown outcomes withhold economics. Incomplete Qlib folds are withheld. This experiment uses a common slot and sector budget. It does not reproduce the quote book, live capacity or a prospective trading result.

See [practice](CASH_PRACTICE.md), [recovery](CASH_RECOVERY.md) and [the FX discovery boundary](protocols/fx-p2.md).
