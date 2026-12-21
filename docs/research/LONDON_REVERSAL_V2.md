# EUR/USD London reversal · history repair and second replay

21 December 2026 · **Failed validation on both feeds. Shadow observation only.**

The revised detector reproduces the supplied example without manual levels. Detection increased, and aggregate performance deteriorated. The original validation, cost, exposure and promotion requirements remain in force. The momentum paper book is separate.

## Same dates and risk rules

Each run covers 21 December 2021 through 20 December 2026, with 3,912 hourly London windows on 1,304 weekdays. These periods overlap across brokers. The data-only control runs the original signal rules on the restored history. The revised detector uses the same restored data. Returns include execution costs and are measured in units of initial risk. These are research simulations, including disqualified periods.

| Feed and detector | Trades after exposure limits | Net R | Higher costs R | Drawdown R | Qualified months |
|---|---:|---:|---:|---:|---:|
| Exness original | 7 | −0.67 | −1.54 | 3.00 | 0/36 |
| Exness data repair only | 11 | +0.57 | −0.76 | 2.94 | 0/36 |
| Exness revised | 43 | −12.69 | −17.44 | 15.53 | 0/36 |
| Demo original | 26 | −4.61 | −9.60 | 9.39 | 0/36 |
| Demo data repair only | 27 | −3.35 | −8.40 | 8.29 | 0/36 |
| Demo revised | 61 | −9.36 | −19.64 | 15.76 | 0/36 |

Exness had 24 stops, 19 time exits and no 3R hits. Demo had 37 stops, 19 time exits and five 3R hits. Neither ledger had unpriced exits. The three diagnostic test years had 5, 9 and 5 trades on Exness and 8, 10 and 10 on demo. The minimum is 60 per year. The largest quarterly calibration samples were 3 and 7 against the minimum of 100. No model was fitted. The shared walk-forward gates, annual checks and 10R drawdown limit are unchanged. No month qualified for the validated book. Reusing these five years to investigate defects makes these results exploratory.

## Historical coverage

The old test required quotes in all 60 minute slots even for H1 context. Some sessions opened late or had quiet minutes. A missing minute alone cannot tell whether an H1 price is wrong. The repair runs independently on each broker, with a prior-day warmup and a separate H1 record. It never generates a substitute tick or M1 price.

- Exness recovered 3,260 EUR/USD and 2,664 GBP/USD hourly bars from checksummed tick partitions. Each reconstructed hour needs all 12 five-minute buckets and a maximum five-minute tick gap including both boundaries, following the project's CRT history rule. The remaining partial hours include 480 delayed opens between five and six minutes. Longer gaps remain excluded.
- Demo recovered 641 EUR/USD and 749 GBP/USD hours by checking all four tick-derived prices against the broker H1 series. A fresh read confirmed a tick outage on 26–27 May 2025. For hours with zero ticks, two complete broker M30 bars had to reproduce the H1 open, high, low and close exactly. This restored nine further EUR/USD and ten GBP/USD bars for context. A conflict with observed ticks blocks recovery.
- The 60-minute EUR/USD spread history still requires actual minute closes. No hourly replacement is used for M5 confirmation, intrabar timing, spread, fills or exits. The scans never carry a gap across an unavailable hour. The weekend label identifies a lookback that reached the Sunday pre-open boundary without finding a usable gap.

## Detection changes

Both directions use EUR/USD with GBP/USD SMT during the existing 02:00–05:00 New York session. The detector considers every intact directional H1 fair value gap within the last 12 closed hours. An older touched gap can now be selected even if a newer gap exists. The first completed opposing M5 sweep through the prior H1 extreme and into a gap commits the attempt. Ties go to the newest touched gap before checking the outcome.

A wick sweep can close back inside the prior range. When a sweep closes outside it, the extreme can continue developing until the first reclaim or CISD break, whichever arrives first. The stop then locks one increment beyond the extreme. A stop breach after reclaim cancels the setup. The first strict bid break of the opposing candle's open must land inside the previous H1 range. Failed breaks cannot be retried. SMT still requires exactly one pair to take its own displacement-candle extreme through the break. The later executable tick, spread and cost filters, 3R target and 60-minute holding limit follow the [original study](LONDON_REVERSAL.md).

## Where setups were lost

The rows below are mutually exclusive final dispositions of the 3,912 windows per feed.

| Outcome | Exness | Demo |
|---|---:|---:|
| Unverified H1 context or missing spread history | 804 | 77 |
| Weekend boundary reached without a gap | 0 | 252 |
| No intact gap in full history | 599 | 983 |
| No qualifying M5 sweep | 1,395 | 1,461 |
| Tick coverage or freshness failed | 14 | 8 |
| No first CISD break before expiry | 280 | 288 |
| Stop, earlier extreme or range invalidation | 403 | 425 |
| No SMT | 280 | 281 |
| Cost or relative spread veto | 70 | 32 |
| Next executable quote failed | 24 | 42 |
| Blocked by exposure policy | 0 | 2 |
| Simulated trades retained | 43 | 61 |

Under the old rules with repaired data, 698 Exness and 719 demo attempts were invalidated at the stop before a break. The revised rules reduced these counts to 325 and 344. Of all revised pre-exposure fills, 29 on Exness and 36 on demo came from those previously invalidated windows. The larger sample still loses money.

## Supplied case and verification

The 21 December 2026 example falls outside the test dates. The demo Sunday open was at 22:01 UTC for EUR/USD and 22:02 UTC for GBP/USD. The forward detector independently identified the 1.06730–1.06773 H1 gap, EUR/USD holding above 1.06686 and GBP/USD breaking below 1.27692. It detected the first bid break above 1.06747 at 08:22:26.521 UTC. The next tick at 08:22:26.561 gave a simulated entry of 1.06752 with stop 1.06688. The cost-adjusted 3R target of 1.06948 was reached at 09:13:58.240. This is a historical reproduction, excluded from the study and paper ledger.

Each of the 137 candidates per feed that reached the cost check was replayed with quotes cut off at the signal timestamp. The decisions matched. All 106 pre-exposure fills used the first later tick and correct price side. Both saved ledgers passed checks for hashes, timestamps, SMT, target arithmetic, returns and stressed costs.

## Reproduction

Run the following from the project root. Initial demo capture uses a connected read-only MetaQuotes-Demo terminal. Subsequent runs reuse the checksummed local series.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --demo
```

The [Exness report](../../storage/research/market/ai-data/reversals/london-reversal-2/31342b0262f542409e2ef688a00f1a6c/report.json) and [demo report](../../storage/research/market/ai-data/reversals/london-reversal-2/demo/875a938b71db42488f6a8f305d04ccf2/report.json) sit alongside the source inventory, coverage records, per-window outcomes, control run and trade ledgers. All reports are local. The [Agents monitor](http://127.0.0.1:4180/?agentLive=1) reads the revised shadow ledger.
