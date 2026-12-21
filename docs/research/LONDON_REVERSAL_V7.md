# London reversal · finding missed 3R setups

21 December 2026 · **Discovery found additional 3R hits on both feeds and failed validation on both.** More than half the trades never reached +1R. The new detector increased total losses. It runs as a separate read-only observer in [Agents → Live AI → Discovery](http://127.0.0.1:4180/?agentLive=1). The momentum paper book, earlier observers and validation thresholds are unchanged.

## What limited detection

The [original detector](LONDON_REVERSAL_V2.md) admitted 43 Exness and 61 demo trades over five years. Only five demo trades reached 3R. Subsequent experimental entry filters removed four of those five through the extra M5 pause alone. The [historical persistence rule](LONDON_REVERSAL_V6.md) ultimately rejected everything. Discovery branches from the original detector before those experimental vetoes. This isolates setup recognition. It does not use the pause, pair prediction, speed or persistence experiments as additional entry requirements.

Two patterns were missing.

1. **A fresh H1 sweep while the peer holds.** The old code compared both pairs exclusively to the middle candle of the H1 gap. Of 280 Exness and 281 demo breaks marked as lacking SMT, EUR/USD had held its displacement reference in 220 and 231 respectively. Discovery first checks the original comparison. If it fails, EUR/USD must strictly sweep the previous completed H1 extreme while GBP/USD strictly holds its own extreme from that same hour. Equality fails. The gap and CRT requirements still apply. A later peer tick cannot confirm an earlier break.
2. **A sweep and reversal inside one M5 candle.** The original setup required the sweep candle to finish against the trade. A fast recovery could close in the trade direction and disappear from detection. Discovery also watches the immediately preceding completed opposing M5 candle's open. A raid through the previous hour’s boundary into the gap must occur before the first strict break of that open during the next M5. The stop locks one increment past the raid extreme at reclaim. A spoiled wick cannot retry that open. The current candle can form a separate conventional setup if it closes against the trade. A genuine first break consumed by a veto cannot be retried.

An initial implementation incorrectly consumed the hour when a provisional wick was spoiled before confirmation. This suppressed 25 Exness and 33 demo entries compared with the paired-hour replay. Mirrored tests now cover this case. The tables below use the corrected replay.

## Five-year comparison

Each run uses the same tick archive for 21 December 2021 through 20 December 2026, 1,304 weekdays and 3,912 London hours per feed. The two feeds cover overlapping market events. The detection changes were evaluated separately and together. Counts include only fills after exposure limits. Returns are in units of initial risk after simulated execution costs.

| Feed | Detector | Trades | 3R hits | Net R | Higher costs R | Max drawdown R |
|---|---|---:|---:|---:|---:|---:|
| Exness | Original | 43 | 0 | −12.69 | −17.44 | 15.53 |
| Exness | Previous H1 comparison added | 78 | 1 | −14.47 | −23.28 | 16.74 |
| Exness | Intrabar wick added | 46 | 1 | −11.70 | −16.76 | 14.72 |
| Exness | **Discovery, both** | **81** | **2** | **−14.00** | **−23.10** | **17.43** |
| Demo | Original | 61 | 5 | −9.36 | −19.64 | 15.76 |
| Demo | Previous H1 comparison added | 97 | 10 | −16.88 | −33.61 | 22.17 |
| Demo | Intrabar wick added | 63 | 6 | −7.43 | −18.13 | 13.84 |
| Demo | **Discovery, both** | **104** | **11** | **−11.43** | **−29.72** | **17.03** |

- Exness kept all 43 prior fills. The 38 new fills produced two targets, 19 stops and 17 time exits for −1.31R.
- Demo kept 59 prior fills, including all five targets. The 45 new fills produced six targets, 28 stops and 11 time exits for −4.07R. Two previous −1R stops were displaced by earlier wick events. The replacement on 21 January 2022 also stopped. The 30 October 2025 break failed SMT. Seven simulated demo entries were blocked by exposure rules, including three potential targets. They receive no credit.
- The eight additional targets across the two feeds occurred on seven different dates. Both feeds observed the 15 March 2022 reversal.

[All executions](../../storage/research/market/ai-data/reversals/london-reversal-7/review/all.csv) · [Additional executions](../../storage/research/market/ai-data/reversals/london-reversal-7/review/added.csv) · [Every 3R hit](../../storage/research/market/ai-data/reversals/london-reversal-7/review/targets.csv) · [Reconciliation](../../storage/research/market/ai-data/reversals/london-reversal-7/review/audit.json)

## Where the opportunities went

These dispositions are mutually exclusive. Missing history and quote gaps are kept separate from observed market failures. The incomplete H1 count can also indicate an interrupted lookback with no usable gap found before the interruption.

| Final outcome per London hour | Exness | Demo |
|---|---:|---:|
| Incomplete H1 context or spread history | 804 | 77 |
| Weekend boundary reached without a usable gap | 0 | 252 |
| No intact FVG | 599 | 983 |
| No qualifying sweep | 1,381 | 1,449 |
| Tick data or freshness problem | 14 | 8 |
| No CISD break in time | 268 | 280 |
| Stop, range or earlier extreme invalidation | 396 | 411 |
| Neither SMT reference confirmed | 182 | 187 |
| Cost or spread veto | 144 | 67 |
| Next executable tick failed | 43 | 87 |
| Exposure veto | 0 | 7 |
| Filled | 81 | 104 |

Finding a valid entry and reaching 3R are separate challenges. Required distance is measured from the liquidation side at the break to the cost-adjusted target calculated at the subsequent fill. The historical path statistics below are offline diagnostics only.

| Price path | Exness | Demo |
|---|---:|---:|
| Median required move | 23.50 pips | 17.75 pips |
| Median previous H1 range | 13.70 pips | 11.50 pips |
| Median of individual distance / range ratios | 2.01× | 1.59× |
| Required more than the previous hour's range | 74/81 | 86/104 |
| Never reached +1R before exit | 55/81 | 64/104 |
| Never reached +2R before exit | 72/81 | 83/104 |
| Stops / time exits / targets | 43 / 36 / 2 | 63 / 30 / 11 |
| Reached the target only after a stop, by the deadline | 2 | 4 |

The prior range is a scale comparison, not a forecast. The order still has to cover spread, entry and exit slippage and travel three times the initial risk within the original 60-minute clock. A positive time exit never counts as a target. Later recoveries after stops receive no credit.

## Validation and verification

| Feed | Later three annual trade counts | Later targets | Later net R | Highest train / calibration count | Qualified months |
|---|---|---:|---:|---:|---:|
| [Exness](../../storage/research/market/ai-data/reversals/london-reversal-7/b88f658d740647109374e86eb68688f1/report.json) | 7, 14, 10 | 0 | −6.69 | 61 / 6 | 0/36 |
| [Demo](../../storage/research/market/ai-data/reversals/london-reversal-7/demo/7b9ae382a3f441e1aa0a93799c168ff1/report.json) | 16, 15, 16 | 4 | −5.93 | 82 / 14 | 0/36 |

Training and calibration still require 100 observations each. Each annual check requires 60 trades on at least 36 dates, at least eight in each quarter-sized block and three positive blocks. The existing 10R drawdown ceiling, uncertainty, stressed costs, missing-price, exposure, cooldown and loss checks remain in place. Even the most active year is below one third of the trade minimum. These repeatedly examined dates are exploratory. No eligibility or promotion follows from the higher count.

The controls reproduced the original attempt files and ledgers byte for byte. Every timestamped event was recomputed with both streams truncated at that timestamp. The ledger review independently checked the two pairs' extremes, direction, strict break, stop, target arithmetic, next quote, actual exits and returns. No filled trade had an unpriced exit.

**21 December reference** · A separate demo replay found the supplied long using the original displacement comparison. It broke at 08:22:26.521 UTC at bid 1.06748. The simulated fill 40 milliseconds later was 1.06752, stop 1.06688 and target 1.06948. The target hit at 09:13:58.240 UTC. This example is outside the five-year window and was excluded from both ledgers.

## Reproduce with the same archives

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --discovery
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --discovery --demo
.\.venv\Scripts\python.exe -m scripts.ai_reversal_review --discovery
```

The separate observer uses `scripts.ai_reversal_live --discovery`. It cannot place broker orders or add fills to the momentum paper book.
