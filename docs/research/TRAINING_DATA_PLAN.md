# TradeForge training data plan

The first collection covers Indian cash equities, spot FX, USD gold and silver, and CME Micro E-mini Nasdaq-100 futures. The metals assumption is XAUUSD and XAGUSD on the current MT5 feed. Exchange-traded metal futures would need additional datasets and contract specifications.

| Market | Initial instruments | Source and next step |
|---|---|---|
| India | Current NSE and BSE listings, benchmarks and sector indices | Backfill minute OHLCV from Upstox or Kite. Extend the Yahoo-only sector, previous-session and participation checks before using broker data in agent replay. Track dated listing identifiers, corporate actions and tariff changes. |
| FX | EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD, NZDUSD | Exness Standard bid/ask ticks and UTC minute bars. Keep other feeds separate for validation. |
| Gold | XAUUSD | Exness Standard spot quotes. Recheck the execution venue's contract size and price grid before simulation. |
| Silver | XAGUSD | Exness Standard spot quotes and separate MT5 evidence for missing dates. |
| Nasdaq-100 futures | MNQ by expiry | Obtain individual CME contracts, trade prints, best bid/ask and definitions from a licensed historical source. Verify costs and access before downloading. |

## AI Data Center

Open AI Data Center in either workspace. Sync now checks the rolling five-year UTC window through yesterday. Daily sync runs once after 03:00 UTC while the local API's manual workers are active. Pausing it stops future scheduled runs. India uses its own Upstox queue and daily continuation for each submitted exchange, symbol and ISIN. [Set up Upstox in India → Settings](../CONNECTED_MARKETS.md#connect-upstox-from-india-settings) or configure `TRADEFORGE_UPSTOX_ACCESS_TOKEN` locally. The queue starts no earlier than January 2022.

For a standalone backfill, run `.venv/Scripts/python.exe -m scripts.ai_index` from the project root. Add `--offline` for cached sources only. SHA-256 checks protect cached bars. The collector validates source identity, price grid, timestamps, bid/ask order and Parquet readback when building files. A nonzero exit means at least one monthly partition failed. Rerun to retry.

The default root is `storage/research/market/ai-data`. The machine-readable `index.json` lists current monthly partitions. Read only listed files under `minutes/<symbol>/YYYY-MM.parquet` after a completed run and check the stored SHA-256. The directory can retain older files as the window moves. Prices use integer units of 0.00001. Timestamps mark the start of a minute in UTC. Bid and ask each have open, high, low and close columns. Tick count measures quotes. Preserve source order when timestamps tie.

Original inputs are monthly ZIPs in `raw` and previously stored daily Exness Parquet files in `storage/midnight-history/exness` and `storage/crt-five-year/ex-extra`. Each output has a JSON source receipt. Empty weekdays can include holidays. A day with data may have intraday gaps. Never forward-fill missing prices into simulated fills. To capture a separate comparison for a recorded empty weekday with MetaQuotes-Demo, use `.venv/Scripts/python.exe -m scripts.ai_supplement XAGUSD 2026-03-30`. The quotes and bars stay in `alternate/mt5`.

The initial 20 December 2026 audit covered 20 December 2021 through 19 December 2026 inclusive. The last quotes were on Friday 18 December. All 549 symbol-month files passed checksum, chronological order, OHLC bounds and tick-count checks. They contained 794,769,985 quotes and 16,434,637 minute bars. XAGUSD and NZDUSD lacked 30–31 March 2026. Separate MT5 files cover these four instrument-days. Both metals also lack 24 December 2021 and the five Good Fridays. Other intraday breaks remain, including several pairs on 2 April 2024.

## Multi-timeframe models

Use **Retrain models** in AI Data Center or run `.venv/Scripts/python.exe -m scripts.ai_train` from the repository root. The selector trains separately on the seven Forex pairs together, XAUUSD and XAGUSD. The chosen reward multiple is saved with training settings and defaults to 2. Collection and training take the same local SQLite lease. Daily collection does not promote models or change any trading agent.

### Strategy and timeframe selection

For each completed trigger candle, compare its higher timeframe using 15m/1m, 1h/5m, 4h/15m, 1d/1h and 1w/4h. Only a previous closed higher bar can inform a decision. The earliest entry uses the next available opening quote at that boundary. Exness Standard is the sole training source. The separate broker replay below only scores frozen models. Candidate families are breakout, SMA trend, pullback, range fade, CRT reclaim, fair value gap, liquidity sweep, structure shift, order block, change in state of delivery, paired SMT divergence and London breakout. These are research definitions in `scripts/ai_opportunities.py`. The London window is fixed at 07:00–10:00 UTC. Paired signals require matching closed timestamps. The five saved Midnight versions require MT5 and a pinned calendar from December 2025. They provide no eligible observations before the June 2025 validation boundary. Cash equity strategies also remain separate.

The original strategy selector requires estimated friction within 30% of the initial stop distance. The stop is based on 1.6 times the average of 14 observed bar ranges, with a minimum distance. Fit four market regimes by clustering relative range expansion and directional efficiency using only training observations. A LightGBM model estimates pooled net R. Another estimates the difference between protected and fixed outcomes for the same setup. Rank by pooled score plus half the absolute difference for adaptive management. Compare with a fixed-exit alternative on validation. Retain the highest ranked setup per symbol and minute. Limit to one active trade per symbol and a five-minute cooldown.

Fit on history before validation. Retain a seeded 8% of M1 and 35% of M5 training proposals and all slower proposals. Evaluate all qualifying proposals on later dates. The first 91 validation days govern early stopping, and the next 92 choose management and a score cutoff. Discard training and validation outcomes with quote gaps. Compare the 95th, 99th, 99.5th and 99.9th validation score percentiles with a zero floor. Require at least 25 trades on 12 dates and positive mean R after a daily variability penalty. When none qualifies the selector stays flat. A separate diagnostic cohort uses adaptive management and the validation 99.5th percentile without the floor. Diagnostics must never be reported as approved trades.

### Simulation assumptions

Buy at the ask and liquidate on bid prices. Shorts reverse those sides. Add adverse slippage per fill of 0.00001 for most pairs, 0.001 for USDJPY and XAGUSD, and 0.01 for XAUUSD. Use the [Exness Standard commission schedule](https://www.exness.com/standard-accounts/). Close by 20:45 UTC, ahead of the [overnight swap boundary](https://get.exness.help/hc/en-us/articles/360014709151-About-swap). Stress applies twice the slippage and USD 3.50 per lot per side to the same fills. It does not refit the targets. The simulation has no historical execution latency, account-specific invoices or order-book depth.

The target is set to the requested multiple of planned risk after estimated execution charges. Price gaps, stop-first ambiguous candles and time exits can change realized R. Maximum holding times by trigger are 30, 60, 120, 240 and 360 minutes. Protection activates only after a completed close. At 1R move to cost-adjusted breakeven. At 1.5R lock 0.5R. If the next quote minute is missing before an exit, flag the gap and exclude it from priced totals. Those omissions can bias returns. Drawdown uses accumulated realized R in exit order with simultaneous exits grouped. It excludes unrealized losses and portfolio leverage.

Each versioned training directory contains the source inventory, datasets and model folders. Read `dataset.json` for symbol IDs and costs, `evaluation.json` for the input list, cluster parameters, thresholds and checksums, `model.txt` for net R and `exit.txt` for the protection advantage. Files named `trades.parquet` contain selected outcomes, with prices in units of 0.00001. Filter on both `priced` and `diagnostic_only`. The archived direction classifier used the same test year, so these comparisons are retrospective. A forward test on new dates is needed.

### Risk-aware selector and historical replication

The third version adds 15, 60 and 240-minute trend features, path efficiency, coverage, spread and volatility comparisons. Trend features end before the entry quote. The current spread is observable at entry. Repeated signals from the same symbol and hour receive inverse square-root frequency weights. Admission requires modeled friction of at most 15% of the initial stop distance, an opening spread at most 1.75 times the preceding hour's average, 95% coverage of that hour and at least half the intended holding period before cutoff.

The model discounts overestimated returns for a strategy and timeframe using the preceding 42 calendar days of resolved paper outcomes. The current day is excluded. Each date counts once and penalties shrink toward zero. Validation also checks whether the result remains positive after removing the best day. At most one position per model can be active across its symbols. New entries pause for 60 minutes after a loss or 15 after other exits. The system stops entering after three attempts or a realized 2R loss in a UTC day, or a realized 4R loss during a Monday-based UTC week. Gaps close admission for the day. These are limits on new entries and cannot guarantee maximum losses.

The separate sizing simulation uses 50% exposure after a realized drawdown of 3 base-risk units and 25% after 5, recovering exposure as the simulated equity recovers. It assumes fractional size, changes no entry or exit, and leaves the configured 1:2 target intact. Results use base-risk units. Main results retain equal risk per trade. Mean basis points use equal notional per trade, which can produce a different sign.

Run `.venv/Scripts/python.exe -m scripts.ai_history_check` to verify the isolated January 2019 through October 2021 archive, then `.venv/Scripts/python.exe -m scripts.ai_replication` to refit and compare the prior and risk-aware selectors. The earlier block contains 306 monthly files. The replication trains through 1 May 2020, validates from 2 May through 31 October 2020 and tests from 1 November 2020 through 31 October 2021. Both policies receive identical archival inputs. No model fitted to later dates scores the earlier period. The main rolling five-year archive remains separate. This is a retrospective replication and provides no evidence from after 18 December 2026.

The comparison lives under `replications/201901-202110/comparison.json` in AI Data Center storage. Each version has a `review.csv` with UTC entry time, side, execution levels, charges, result and validation status. Missing exit prices stay blank. A skipped policy makes no approved trades, even when its diagnostic simulations show a gain.

### Version 4 consistency checks

The v4 research selector fits fixed and protected payoffs separately. Both targets restore the known opening spread and assumed slippage during fitting, then subtract those costs once when ranking. The realized trade ledger still uses executable bid and ask prices. The protected choice takes a quarter of the disagreement between the two forecasts off the winning score. Training weights decay with a 540-day half-life. This version limits each market model to two entries per UTC day, with 90 minutes of rest after a loss and 30 after other exits. New entries stop at 2R of daily losses or 3R of weekly losses.

The last 92 validation days are divided into three consecutive blocks. A cutoff needs at least four trades in each block, positive net R in two blocks, at least 25 trades on 12 dates, positive results with doubled estimated slippage and the existing daily uncertainty checks. Unknown exits count as minus 1R for this consistency calculation. The primary results exclude trades that could not be priced and list them separately. Calibration with fewer than 100 fully priced setups cannot authorize trading. The older selector is preserved for isolated comparisons. Its score does not incorporate the three-block test.

The separate pause simulation suspends entry at a 5R drawdown and watches the uninterrupted paper series until it recovers to within 2R of its high. It resumes on the next opportunity. The 5R trigger does not cap future losses. This sensitivity check does not alter the main simulation or the scaled position test.

Use `.venv/Scripts/python.exe -m scripts.ai_fresh_check 2018` to compare both versions on a separate 2016–2018 archive. The test covers calendar 2018. Use `.venv/Scripts/python.exe -m scripts.ai_fresh_check gap` with the 2019–2021 replication archive available for the second comparison. This one refits through 1 May 2021, validates through 31 October and tests only 1 November through 19 December 2021. Existing earlier observations are reused for fitting, and the December file is truncated before the main archive starts. These are distinct historical tests. They provide no forward evidence after 18 December 2026.

The test selector in AI Data Center reads `comparison.json` under `replications/201601-201812` and `replications/to-20211219`. `control` contains v3 and `training` contains v4. Archived v2/v3 results remain under `replications/201901-202110`. If a split lacks enough history to fit, the report lists the available rows and omits that model's scores. A fitted model may also produce zero trades. Neither case establishes profitability.

### Version 5 and the independent quote feed

The previous v5 model retains the two v4 exit models, five timeframe pairs, 12 setup families, exposure limits and 1:2 default. Repeated signals at the same minute and symbol receive less training weight. The stop uses the mean of 14 bar ranges multiplied by 0.65 times the square root of the available holding period in trigger bars. The multiplier stays between 1 and 3. Entries require costs within 15% of stop distance and at least half of the usual holding period before 20:45 UTC.

A 90-day early validation period precedes 365 days of calibration. Early validation fixes candidate thresholds. The rolling entry floor uses the median daily 99.5th percentile from the preceding 42 days once ten daily observations exist. A separate adjustment uses the previous 90 days of prediction errors per strategy and timeframe, with equal weight per observed day and a 40-day prior of zero error. It ignores unpriced exits. All labels expire on the entry day. The current UTC day contributes to neither adjustment.

Calibration requires at least 60 trades across 36 days, eight in each of four consecutive periods and gains in at least three. The remaining periods together must be profitable after dropping the best. Results must also survive doubled slippage and the daily variability check. A failed model produces zero approved simulations. Its adaptive diagnostic sample uses the early 99.5th percentile and the rolling floor, so it can include negative forecasts. The separate reported stress test also adds USD 3.50 per lot per side, holding the original risk and exit decisions constant.

Run `.venv/Scripts/python.exe -m scripts.ai_cross_feed` with the MetaQuotes demo terminal connected to collect 29 weeks from 31 May through 18 December 2026. Run `.venv/Scripts/python.exe -m scripts.ai_feed_replay 4ab93a7c284549ba9f4f9cb93774c4ab` after a complete 2R training run with a test period starting by 31 May. It loads both sets of models, regimes and validation cutoffs, checks their hashes and replays the separate feed from 1 August. The initial rolling statistics use the available warm-up history. Three missing silver weekdays fell in warm-up. The dates overlap the Exness test, so this comparison measures sensitivity to quotes rather than forward performance. Results are in `replications/mt5-202606-202612/comparison.json`, with a CSV per run in `scores`. See the [v5 review](MODEL_V5_REVIEW.md).

### Version 6 market-specific entry models

The current default trains loss-weighted gold regression, a five-class silver outcome distribution and Forex LambdaRank across simultaneous opportunities. See [the v6 report](MODEL_V6_REVIEW.md) for the exact split, fees, capture commands, validation failures and 19:55 metal close sensitivity. For v6, both `model.txt` and `exit.txt` predict net outcomes using the mapping stored in `evaluation.json` under `entry`. Never apply the v5 spread deduction to these predictions.

### Sampling correction

The archived v5 and v6 reports and the first weekly search predate a sampling correction. Later signal counts could shift which earlier one-minute and five-minute training examples survived subsampling. Treat these runs as exploratory. New sampled runs draw only for pre-validation rows and require the training-only-v1 cache marker. The full walk-forward archive retained every eligible trigger before the separate per-window training cap, so it never used that subsampling path.

### Continuous historical walk-forward loop

The [walk-forward report](WALK_FORWARD.md) documents both refit frequencies, success checks, recorded outcomes and CSV paths. A completed walk-forward study takes precedence over the weekly search in AI Data Center. The existing schedule then runs the rolling study after a successful sync advances the archive and brings newer quotes for every instrument. Each cycle reuses the five-year history. The service must be running for daily collection. Pause future runs in AI Data Center to stop the schedule. Live deployment stays separate.

### Earlier weekly research loop

Use **Retraining loop** in AI Data Center to enable or pause future runs. It runs locally after a successful history sync when at least seven calendar days have elapsed since the previous completed archive boundary and every instrument has a newer quote. The local API must be running for automatic sync. Pausing future runs leaves a current run alone. The schedule stops when all three markets pass together. No search writes live trading settings or replaces the standard model training run.

Run `.venv/Scripts/python.exe -m scripts.ai_search` to process a complete archive once. Repeating the same completed archive returns its existing results. Each market compares all setups, liquid hours (07:00–16:00 UTC), the two fastest timeframe pairs and the three slower pairs. Each profile fits the market's native model twice (fixed and protected exits), Huber regression with fixed exits and a binary win predictor with protected exits. The 90 days before validation map non-native predictions to R. Entry thresholds use the 99.5th and 99.9th percentiles of those scores with a zero floor, plus the rolling floor from earlier days. Metal entries require the full planned horizon to fit before 19:55 UTC. Forex uses 20:45 UTC.

Only one finalist per market sees the last 365 days. When no candidate passes validation, the best remaining candidate gets a diagnostic test and cannot pass overall. Both years require at least 60 priced trades over 36 days, eight trades in each of four time blocks, three positive blocks, no unpriced exits and maximum drawdown at most 10R. After deducting drawdown, profit must remain positive under the higher-cost scenario, after removing the best block or day, and after a daily uncertainty penalty. The 1:2 simulation uses the standard charge assumptions above. The rolling windows overlap across runs and have been studied before. Passing research checks does not establish future profitability.

Under `storage/research/market/ai-data/search`, `current.json` gives progress and `schedule.json` holds the repeat setting. Each run has its own directory with source inventory, per-market trial results, fitted models, frozen selection, evaluation and a consolidated diagnostic `review.csv`.

### Earlier direction classifier

Each observation starts on a UTC quarter hour. The seven resolutions are 1, 5 and 15 minutes, 1 and 4 hours, daily and Monday-based weekly. Eight observed, closed bars per resolution supply the lookback. Each resolution contributes body, momentum, range, position, mean range, relative tick activity, coverage and age. Five momentum alignment features link 15m/1m, 1h/5m, 4h/15m, 1d/1h and 1w/4h. Time of day, weekday and the last completed minute's closing spread bring the total to 65. Forex adds an instrument category. Partial historical bars carry their observed coverage. No prices are forward-filled.

The target is whether the closing midpoint exceeds the opening midpoint over the next 15 minutes. A tie counts as flat or down. The decision uses only rows before that interval. The dataset requires 15 consecutive past minutes and 15 consecutive future minutes. Excluding intervals with incomplete future quotes can bias simulation results. The examples use only the Exness feed. MT5 supplements stay separate.

Training precedes a 183-day validation interval and a final 365-day holdout. Samples crossing split boundaries are purged. Validation log loss determines early stopping. Only forecasts whose absolute distance from 0.5 exceeds the validation period's 90th percentile qualify for a simulated trade. This fixes the cutoff before the holdout. Accuracy includes all eligible forecasts. The comparison predicts the most frequent training class. Longs enter at the first ask and exit at the final bid of the 15-minute interval. Shorts enter at bid and exit at ask. Average basis points weight each selected trade equally, including simultaneous Forex positions. These estimates omit commissions, slippage, latency and account sizing.

Under `market/ai-data/training`, `current.json` describes the most recent attempt and `latest.json` identifies the last fully successful run. Each run has a source manifest and one folder per model. The folders contain feature Parquet files, the symbol order and input list in `dataset.json`, a native `model.txt`, `holdout.parquet` with predictions and simulated results, and `evaluation.json` with parameters, checksums, thresholds and scores. Use only the input columns listed in the evaluation file for inference. Entry timestamps are UTC minutes since the Unix epoch. Outcome columns must stay out of the input matrix. Repeated evaluation on the same holdout provides a reproducibility check. Any later tuning based on those results needs fresh forward evaluation.

## MNQ cost check and import

[Databento's historical credits](https://databento.com/docs/faqs/usage-pricing-and-data-credits) may cover a first download. Check the remaining balance and [estimate the cost](https://databento.com/docs/api-historical/metadata) for the exact dates and symbols first. An example with the optional Databento SDK and a locally configured key only requests a quote.

```python
import databento as db
print(db.Historical().metadata.get_cost(
    dataset="GLBX.MDP3", symbols=["MNQ.FUT"], stype_in="parent",
    schema="ohlcv-1m", start="2021-12-20", end="2026-12-20"))
```

The [parent](https://databento.com/docs/conventions/symbology) includes spreads. For import select only quarterly outright symbols, for example MNQH5, with raw symbol mapping. Save uncompressed [OHLCV-1m](https://databento.com/docs/schemas/ohlcv) CSV with prices in index points and ISO UTC or nanosecond timestamps in `mnq-inbox`. Required fields are `ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume,symbol`. Sync imports each valid file transactionally to `mnq.sqlite3`, keyed by contract and UTC second with prices in quarter-point ticks. A conflicting duplicate rejects that file. The importer makes no Databento network requests.

## Source checks

On 20 December 2026 a five-minute [MT5 tick request](https://www.mql5.com/en/docs/python_metatrader5/mt5copyticksrange_py) beginning at 15:00 UTC on 1 December returned 2,231 XAUUSD and 4,152 XAGUSD observations. All had a positive bid and an ask at least as high as the bid. These sample counts do not establish long-term coverage. The current terminal's GOLD symbol refers to Barrick stock. Verify the exact symbol, feed, contract size, quote precision, lot step, trading sessions, spreads, commission and overnight financing before each metals study.

The same terminal exposed USTEC and USTECH100M. Neither is evidence of an MNQ contract. [CME's MNQ specifications](https://www.cmegroup.com/markets/equities/nasdaq/micro-e-mini-nasdaq-100/specs) give a USD 2 multiplier per index point and a USD 0.50 outright tick of 0.25 points. Use a source such as [Databento GLBX.MDP3](https://databento.com/docs/datasets/glbx-mdp3) or a licensed broker export. Keep expiry, instrument ID, session, exchange and clearing fees, broker commission and roll costs. Select the active contract using information available before the session. Use the actual contract for fills and prevent artificial price jumps across rolls from creating signals.

## Collection order

1. Preserve raw quote files by venue, provider, symbol, expiry where applicable, and date. Record provenance, timestamps and checksums. Start with one month per new instrument to assess coverage and storage, then backfill toward five years where available.
2. Check duplicate and missing timestamps, spreads, price increments, holidays and session breaks. Preserve missing intervals. Distinguish exchange volume from quote tick counts.
3. Build session-aligned 1m, 5m, 15m, 1h, 4h, daily and weekly candles. Keep realized costs and returns in the correct contract and currency units.
4. Extend instrument validation, replay eligibility and cost calculations before training. The current agent replay excludes these three instruments. Keep decisions and evaluations separate by instrument and reserve later dates for forward testing.
