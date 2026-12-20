# Market-specific entry models · 20 December 2026

**Keep all three in research.** Each model failed calibration and approved zero trades. Every result here is a diagnostic simulation. The 1:2 default sets the profit target at twice initial risk after modeled costs. Stops, timed exits and protected exits can yield other realized returns.

## How the models learn

All models compare 12 setup families across 15m/1m, 1h/5m, 4h/15m, 1d/1h and 1w/4h. They learn separate predictions for fixed and protected exits. Both heads use outcomes after charges. The v6 scoring step uses net forecasts directly. Models see the current opening spread plus completed bars. The latest peer close at entry minute t belongs to t−1. Missing return endpoints disqualify a candidate.

- **Silver** learns five probabilities for net outcomes split at −0.95R, −0.25R, +0.05R and +0.75R. Training-set averages in each bin convert probabilities into expected R. Additional features measure the direction and size of silver moves relative to gold over 15 and 60 minutes.
- **Forex** uses LambdaRank. Each minute forms one comparison group across seven instruments and available setups. The model learns an ordering from eight levels of realized net R. Signed USD-relative features measure performance against the other six currencies. A regularized linear fit on the early validation period converts each model's margin into net R.
- **Gold** uses downside-weighted regression. A full loss carries 15% more weight than a winning trade, with proportional weighting for smaller losses. The calibration objective deducts peak-to-trough drawdown per trade. Gold can enter once per UTC day and stops taking entries after a weekly loss of 2R. This is an entry limit, not a guarantee against larger losses.

The three models share the v5 chronological split, previous-day score adjustments and four-block validation. Failed models use the higher of zero and the early 99.9th percentile for diagnostic simulations, plus the rolling score floor. No subsequent test was used to choose parameters. Gold's strongest adaptive calibration block accounted for more than the entire net gain. Silver and Forex each had just two positive blocks at the 99.9th percentile. The repeated Exness year cannot establish independent generalization.

## Five-year Exness archive

Training history starts 20 December 2021. The first 90 validation days start 21 September 2024 and are followed by 365 calibration days. The final test spans 20 December 2025 to 19 December 2026. A comparison uses the same dates for both versions.

| Market | v5 net R | v6 net R | v5 drawdown R | v6 drawdown R | v6 stress R | Priced / unpriced |
|---|---:|---:|---:|---:|---:|---:|
| Gold | +24.07 | +20.46 | 23.36 | 10.54 | +18.96 | 233 / 0 |
| Silver | −40.25 | −12.02 | 46.96 | 30.59 | −14.02 | 300 / 1 |
| Forex | −25.49 | −15.51 | 39.02 | 20.11 | −26.58 | 236 / 19 |

Gold's drawdown fell by 55% with 3.61R less net profit. Silver still lost 20.63R on 4h/15m setups, and Forex lost 14.73R on daily/hourly setups. These groups are retrospective diagnostics. Removing them based on this table would reuse the test outcomes during model selection.

## Fresh MT5 quote capture

The MetaQuotes demo feed supplied 184,829,584 bid/ask ticks across 207 instrument-weeks including warm-up from 21 December 2025. The test covered 23 March through 29 May 2026. It uses different quotes from Exness and a different period from the previous MT5 comparison. The dates overlap the Exness test. Neither gold nor silver had a quote on 3 April. No gap was filled with an invented price.

| Market | v5 net R | v6 net R | v5 drawdown R | v6 drawdown R | v6 stress R | v6 priced / unpriced |
|---|---:|---:|---:|---:|---:|---:|
| Gold | −14.00 | −4.92 | 16.16 | 8.94 | −5.16 | 48 / 1 |
| Silver | −4.32 | +5.89 | 10.72 | 4.88 | +5.58 | 53 / 8 |
| Forex | −16.18 | −1.43 | 16.18 | 6.83 | −6.32 | 80 / 0 |

### Earlier metal close sensitivity

The first comparison left nine v6 metal exits unpriced at the 20:00 UTC quote break. A separate check on the same entries closed remaining metals exposure at the executable 19:55 opening bid or ask. It changed one gold and eleven silver exits in v6. No entries were dropped. We chose this check after observing the gap. It is not an independent test of a new exit policy. Forex had no unpriced exits and is unchanged.

| Market | v5 net R | v6 net R | v5 drawdown R | v6 drawdown R | v6 stress R | v6 priced / unpriced |
|---|---:|---:|---:|---:|---:|---:|
| Gold | −13.53 | −4.98 | 15.70 | 9.00 | −5.23 | 49 / 0 |
| Silver | −4.49 | +4.22 | 10.89 | 5.73 | +3.84 | 61 / 0 |

Silver's shortest two timeframe pairs contributed +7.70R together, while 4h/15m lost 3.49R. Gold lost 3.42R on 4h/15m. These results depend on the feed and sample. Only a later paper test with the exit schedule specified in advance can evaluate persistence.

## Execution and reproduction

Use [Exness Standard](https://www.exness.com/standard-accounts/) assumptions for both feeds. Observed bid and ask include the spread. Assume zero commission, one adverse increment per fill (0.01 gold, 0.001 silver and USDJPY, 0.00001 other FX) and no overnight swap because positions close intraday by 20:45 UTC. The higher-cost check doubles slippage and adds USD 3.50 per lot per side with the same fills and initial risk. No live account statements, order book depth or latency estimates were available. Drawdowns use closed trades at constant planned risk.

Run from the repository root with the matching archive and connected demo terminal.

```powershell
.venv/Scripts/python.exe -m scripts.ai_cross_feed --spring
.venv/Scripts/python.exe -m scripts.ai_train
.venv/Scripts/python.exe -m scripts.ai_feed_replay 9d32491d53b64f0eb05f9fc14e144700 --spring
.venv/Scripts/python.exe -m scripts.ai_session_check
```

The recorded run used the checksum-verified v5 setup cache and a 2R target. A full rebuild regenerates these setup examples and uses the configured target. The comparison requires 2R. Data lives under `storage/research/market/ai-data`. v6 run `fabe03f3912646c49360fbf5f3e34928` contains the frozen models and training ledger. The additional feed's trade CSVs live under `replications/mt5-202512-202605/scores/<run>`. The original replay is `review.csv` and the earlier close check is `metals-1955.csv`.
