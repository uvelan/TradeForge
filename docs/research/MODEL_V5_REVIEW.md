# Gold, silver and Forex model review · 20 December 2026

**Decision — keep all three models in research.** All three failed the longer calibration check and approved zero trades. The v5 figures below show what would have happened if the models had taken their diagnostic signals. Every figure is simulated. The previous v4 Exness calibration had accepted gold and silver and rejected Forex, so the sample sizes and eligibility differ between versions.

## What went wrong in v4

Silver lost 38.74R over 221 priced simulations. Its 108 initial stops lost 108R, 24 full targets earned 48R and 89 time exits earned 21.26R. The 15m/1m and 1h/5m signals together accounted for 35.08R of the loss. The change-in-state-of-delivery setup lost 11.97R across 36 trades. Replaying protected exits on the same entries would have lost 40.79R. Exit protection alone did not solve the shortfall.

Forex lost 4.94R over 273 priced diagnostic trades, with 13 additional decisions lacking a reliable exit price. There were 233 time exits and just ten full targets. Range fades lost 11.06R across 53 trades. The daily/hourly timeframe pair lost 8.88R across 79 trades. Strategy and timeframe groups overlap and should never be added together.

## Results on the reused Exness test year

The five-year inventory spans 20 December 2021 through 19 December 2026. v5 used 90 days starting 21 September 2024 for early validation, then a full year of calibration before the test from 20 December 2025 through 19 December 2026. These dates had already been studied. Changing the length of calibration also changes how much history is available to fit the model.

| Market | v4 net R | v4 max drawdown R | v5 priced / unpriced | v5 net R | v5 max drawdown R | v5 higher-cost R |
|---|---:|---:|---:|---:|---:|---:|
| Gold | +11.34 | 23.06 | 447 / 0 | +24.07 | 23.36 | +21.47 |
| Silver | −38.74 | 43.24 | 363 / 1 | −40.25 | 46.96 | −42.14 |
| Forex | −4.94 | 13.48 | 415 / 18 | −25.49 | 39.02 | −46.23 |

Gold benefited from the 4h/15m pair (+15.25R), but its adaptive 99.5th percentile validation trial lost money in three of four blocks. Silver's 15m/1m improved to +4.25R while 4h/15m lost 26.08R and daily/hourly lost 11.93R. Forex's range fades improved to −3.52R but order blocks lost 11.19R and liquidity sweeps lost 10.14R. Both silver and Forex had negative diagnostic cutoffs. A high ranking within a weak group can still imply a negative forecast.

## Separate MetaQuotes demo feed

The capture covered 380,593,702 bid/ask ticks across nine instruments, including warm-up from 31 May. The 1 August to 18 December 2026 replay used separately collected quotes for both versions. Trees, regime centers, exit choice and validation cutoffs stayed fixed. Rolling adjustments used earlier completed days on the corresponding feed. Three silver weekdays were missing in warm-up, 29 June through 1 July. The replay evaluates sensitivity to a different feed over familiar dates. It cannot establish performance on future dates.

| Market | v4 net R | v4 max drawdown R | v5 priced / unpriced | v5 net R | v5 max drawdown R | v5 higher-cost R | Profitable months |
|---|---:|---:|---:|---:|---:|---:|---:|
| Gold | −6.34 | 6.64 | 181 / 4 | +11.47 | 8.79 | +10.45 | 3 of 5 |
| Silver | −11.52 | 17.62 | 161 / 1 | −9.10 | 17.08 | −10.46 | 1 of 5 |
| Forex | −12.91 | 12.91 | 176 / 1 | −7.36 | 9.44 | −21.37 | 2 of 5 |

December is partial. Silver lost money on four of five timeframe pairs. Forex lost 11.08R on daily/hourly and was particularly sensitive to costs. Gold's separate reduced-size simulation earned 4.97R with a 6.70R drawdown. The equivalent simulations still lost 1.07R for silver and 6.57R for Forex. Reducing exposure can reduce drawdown without improving the underlying predictions.

## Costs, verification and reproducibility

One R is initial planned risk. The default target is 2R after modeled charges. Each feed supplies its own observed spreads. Both tests use the [Exness Standard](https://www.exness.com/standard-accounts/) zero-commission assumption with one adverse increment per side and an intraday close by 20:45 UTC, before [rollover](https://get.exness.help/hc/en-us/articles/360014709151-About-swap). The higher-cost scenario doubles slippage and adds USD 3.50 per lot per side to the same fills, measured in original R. Realized account charges, depth and latency are unavailable. Trades with missing exit quotes are excluded from reported P&L. Drawdown measures closed trades at constant initial risk.

Reproducing the fit yielded identical model files and decisions. The checks covered source quotes, initial stop distance, targets, reported exits, cost stress and cutoff time. [Training and replay instructions](TRAINING_DATA_PLAN.md#version-5-and-the-independent-quote-feed) describe the scoring procedure. The run IDs under `storage/research/market/ai-data` are v4 `4ab93a7c284549ba9f4f9cb93774c4ab` and v5 `9d32491d53b64f0eb05f9fc14e144700`. Look under `training/<run>/review.csv` and `replications/mt5-202606-202612/scores/<run>/review.csv` for trade-level data.

The next useful evidence is a prospective paper test on later sessions. Keep the comparison feed out of parameter selection and preserve the zero-trade decision when validation fails.
