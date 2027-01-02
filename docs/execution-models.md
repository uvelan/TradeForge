# Execution-specific offline research

The experiment reads verified local sessions, trains separate XGBoost artifacts and evaluates later dates. Its only outputs are research files and JSON. It does not write operational settings, publish an order or start a service.

## Inputs

Supply separate JSON indexes for training and evaluation, each containing only one venue. A compact example follows. Replace the digest with the SHA-256 of the actual NPZ.

```json
{
  "venue": "NSE",
  "unit": "ist-minute-paise",
  "training_allowed": false,
  "sessions": [
    {"symbol": "ITC", "day": "2026-12-28", "file": "sessions/ITC-2026-12-28.npz", "sha256": "<64 hex characters>"}
  ]
}
```

- NSE and BSE each take one int64 array named `bars` per file. It has 360 rows starting at 09:15 IST. Columns are zero-based minute, open, high, low, close in paise and volume. Mark missing minutes with zero volume. Supply only verified, regular sessions.
- FX takes one sorted UTC day of int64 vectors `ms`, `bid` and `ask` per file. Timestamps are milliseconds since the epoch and prices are in 0.00001 units. Supported pairs are AUDUSD, EURUSD, GBPUSD and NZDUSD. Reject incomplete tapes or quarantine them before inclusion with the reason recorded. Keep simultaneous ticks in source order.
- Use trusted local indexes with stable dated identifiers. Paths are relative to the index. Include each instrument-day once. Use training permission only for data explicitly cleared for fitting. Hash verification establishes file identity and cannot establish provenance, licensing or completeness.

## Run

Use a new destination for each fit, canonical ISO dates and separate manifests. The validation period starts at the first date and ends just before the test date. Use a single index for each period being compared so cumulative loss limits remain in effect. Hash and retain the original code, manifests, indexes, models and evaluation policy before testing.

```sh
python -B -m scripts.execution_research fit FX fx-dev.json fx-model --validation 2026-09-01 --test 2026-10-01
python -B -m scripts.execution_research test FX fx-later.json fx-model
python -B -m scripts.execution_research test FX fx-later.json fx-model --stress
python -B -m scripts.execution_research fit NSE nse-dev.json nse-model --validation 2026-01-01 --test 2026-07-01
python -B -m scripts.execution_research test NSE nse-later.json nse-model
python -B -m scripts.execution_research test NSE nse-later.json nse-model --stress
```

Use BSE with its own files and output directory for the other venue. The development and validation sessions must precede the test boundary. Test evaluation cannot refit. The FX stress flag uses 1,000 ms latency and India uses five basis points of slippage per side. The research API also accepts a 500 ms FX delay.

## Version and execution policy

Each NPZ index must use distinct resolved paths and distinct session data. The reader verifies every file digest, then hashes the shapes and C-order int64 values in the documented array order. The fit records these content digests in `training_sessions` for both training and validation. Testing rejects reused data even if the file was renamed, recompressed or assigned a different day or symbol. The base and stress tests can use the same held-out index.

Both the manifest and the comparison report specify `quote_policy`.

- `cash-timer-v1` uses the Indian one-share timer.
- `legacy-fx-decision-v1` preserves the NPZ workflow above. The FX screen and model apply the cost budget at the decision quote. Reservation and fill retain the gap width and ten-point spread limits.
- `strict-fx-reservation-fill-v1` additionally enforces the fixed-stop cost budget at reservation and fill in strict FX research. Keep these results separate from the legacy comparison.

The `execution-v2` model scope binds each target to its venue, dates, quote policy and training inventory. Prediction rejects mixed policies and any conflicting model binding. The NPZ test command requires a session-bound fit. Preserve older reports and archives for reference. Refit older unversioned or `execution-v1` artifacts in a new directory from the approved development data before evaluating them again.

## Interpretation

India uses the original one-share timer. Features include prior price moves, velocity relative to traded range, session VWAP proxy, same-session volume, price position, opening range, turnover and friction estimates. The screen requires trend confirmation, sufficient price range versus costs and volume participation. The return model estimates after-cost basis points on priced outcomes.

Forex trains one classifier on whether a retest fills and one regressor on realized cents conditional on a fill. The product estimates expected cents per setup before portfolio constraints. The separate quote-cost checks remain mandatory. A frozen validation percentile and a positive score are both required in each market. Do not compare raw scores across venues.

The reference, screen and model each replay their own available capacity. `signals` and `priced` describe candidate opportunities. `fills` and `net` refer to the capped simulation. India cash results are in paise and FX results in US cents. `mean_fill` averages priced opportunities, so it cannot be multiplied by executed fills to reconstruct book P&L. The matched India veto study leaves slots empty for attribution. A skipped book has no measured trade return.

All results are historical. Liquidity, queue priority, delayed quote gaps, regime changes and data availability can affect results. Never use test windows for further model selection while describing them as unseen.
