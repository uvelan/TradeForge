# Upstox Indian cash research

Use the TradeForge Python environment, the existing research storage profile and an output directory outside version control. Configure Upstox in India settings. The app must remember the token locally for a separate Python process to use it, or the project environment must already supply it. Never put a token on the command line.

```powershell
python -B -m scripts.india_train .tradeforge-local/india-study 2026-01-01 2026-12-23
python -B -m scripts.india_train .tradeforge-local/india-study 2026-01-01 2026-12-23 --offline
```

The first command checks the current symbol and ISIN pairs against quotes and caches read-only [Upstox V3 one-minute history](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) by exchange and month. Ranges end before today in India. Both commands verify each page before use. Existing pages remain pinned. Use a fresh output directory for corrected provider history. The offline command needs all requested pages and the same TradeForge calendar profile.

The current universe is ten stocks on each exchange, listed in `scripts/india_upstox.py`. These current listings are a sample with survivorship bias. The results do not represent all historical Indian equities.

## Study design

- Fit separate long-only XGBoost CPU classifiers for NSE and BSE. Use observed one-minute bars from 09:15 through 15:14 IST on dates whose calendar allows that window. Exclude other times and special sessions without that continuous window. Missing bars remain unavailable.
- Evaluate every five minutes from index 30 to 340. Require a traded 21-minute lookback. Use past price returns, range, relative volume and range position. Simulate one share at the next open through the close of the fifteenth following minute. Deduct the existing TradeForge intraday estimate in paise. Spreads, latency and slippage are omitted.
- A missing or zero-volume entry or exit has no realized label. Keep such selections in the unpriced count, exclude them from model fitting and return statistics, and enforce a 15-minute cooldown per symbol even if the outcome is missing.
- Split by distinct exchange date in chronological order, approximately 70% training, 15% validation and 15% test. Use validation for early stopping and the 90th percentile probability cutoff. Report the held-out mean net basis points per priced selection versus taking every eligible non-overlapping entry. Overlapping symbols can share exposure. These are historical estimates, with no portfolio sizing or broker authorization.

Each successful run writes a timestamped folder under `runs`. Read `symbol-holdout.csv` for per-stock results and the exchange subdirectories for `report.json`, page fingerprints, `model.ubj` and held-out observations. Reload and score checks run before writing the CSV. No model is promoted. This workflow is separate from the FX desk, live OHLCV storage, and the Data Center's existing retrain action.

## Five-year walk-forward experiment

Work in the same isolated project checkout with the existing TradeForge calendar and Upstox profile. Keep the raw directory outside Git. The following example uses the stock cache created by the initial study. The fetch option downloads only missing pages. Omit it for offline reproduction with all 1,200 equity and 420 index pages already present. Use fresh dataset and result directories on reruns. Each preparation command covers one year. Run and time them separately.

```powershell
$raw = '.tradeforge-local/india-study/raw'
$dataset = '.tradeforge-local/india-study/walk/dataset'
$results = '.tradeforge-local/india-study/walk/results'
python -B -m scripts.india_prepare $raw $dataset NSE 2022 --fetch
python -B -m scripts.india_prepare $raw $dataset BSE 2022
```

Repeat those two commands for 2023, 2024, 2025 and 2026. The fetch option checks both venues and the shared Nifty series. Then run each exchange separately and verify the saved forecasts.

```powershell
python -B -m scripts.india_walk $dataset $results NSE
python -B -m scripts.india_walk $dataset $results BSE
python -B -m scripts.india_walk_report $dataset $results
```

### Features and data quality

The fixed listing sample uses the existing TradeForge sector map. Both venues use contemporaneous Upstox Nifty Bank, IT, FMCG, Auto, Energy and Infra index candles, plus Nifty 50. Market and sector references use the same exchange-local minute on the same date. No future price is used to fill a missing index level. Entries require the six stock features and eight new features to be finite.

The new features measure distance to session VWAP, its five-minute slope, sector return, stock performance relative to sector, sector performance relative to Nifty 50, broad 30-minute return, 15-minute realized volatility and a signed volatility-scaled market return. VWAP is an approximation from traded minute volume and typical OHLC prices (high, low and close). It includes only observed volume. Equity candles with no trades cannot supply the lookback, entry or exit. Missing endpoints stay unpriced. Contradictory opens and negative volume on the opening minute exclude the listing-day and are logged in its annual JSON manifest. Invalid later prices or volumes stop preparation.

### Chronology and model selection

- Use 2022 as initial history. Score 2023, 2024, 2025 and January–September 2026 in succession. The final comparison uses October 1 through December 23, 2026. Earlier research had already examined some of these dates. The final comparison is withheld from this parameter search and is historical evidence only.
- Each round fits on dates preceding a 90-calendar-day validation window. XGBoost stops early on that window. The candidate grid combines two classifiers and two net-return regressors with score percentiles 90, 96.5 and 99. Training targets for the regressors are clipped to ±120 basis points. Reported net returns remain unclipped. The reference retrains the original six-feature classifier with the 90th percentile on the exact same aligned rows.
- Each round uses validation records available before its test starts. Require at least 100 priced selections and less than 3% unpriced per validation interval. Rank by profitable intervals, then mean minus standard deviation of interval returns, then the worst interval. This relative ranking can select loss-making models. A negative regression cutoff is a research ranking threshold and provides no authorization to trade.
- Keep models, cutoffs, model hashes and score units together. The classifier scores are probabilities. Regression scores are basis points. Thresholds are frozen before each test. The aggregated walk-forward return is the equal-weighted average over priced selections only. Unequal selection counts across time and symbols affect it. It is not portfolio performance.
- The report command reloads each selected model, recomputes scores and cooldowns, checks chronology and manifests, and writes `walk-forward.csv`. Read `report.json` under each exchange for validation trials, aggregate metrics and the final audit. No broker or live strategy integration is enabled.
