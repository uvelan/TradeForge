# Phase 5 · Execution quality

In the Adaptive Midnight playbook choose **Decision policy → Execution quality**. This is a read-only research policy. The original adaptive and learned policies remain available. In **Learning database** select the **Execution quality** dataset for the corresponding decision ledger.

See [phase 6 forward validation](forward-validation.md) for the paired historical and prospective study.

## What the engine learns

The model trains on earlier New York sessions for the same pair, broker and pinned archive. The June 12, 2026 design examples stay out of training. No current-day labels appear in the forecasts. Reference, adaptive and execution studies overlap and must never be concatenated as independent samples.

- **Quote continuity** measures whether the next 30 seconds keep quote age at or below five seconds and spread at or below 15 points. Quotes must bracket the label horizon. At each M3 boundary with a valid initial quote, the tick count from 60 seconds earlier through the decision (both endpoints included), current quote age and spread determine one of 12 groups. The tick bands start at 0, 30 and 90. The age and spread splits are 1,000 ms and 10 points. The reported probability adds one clean and one adverse observation for smoothing.
- **Abstention** requires at least 100 earlier matching windows and an upper Wilson endpoint below 25% clean windows. This threshold is an experimental heuristic. Observations within a session can be correlated. The interval does not establish a safety guarantee.
- **Fill probability** starts after 10 prior control orders. It uses up to 20 nearest orders by quote frequency, age, spread and executable distance from entry relative to risk. Five equivalent observations at the smoothed historical pair and feed fill rate reduce sensitivity to a small sample. The estimate is descriptive. The model learns from the phase 4 control even when phase 5 skips an order, so its own decisions do not remove training examples.

A forecast can veto an existing setup. It cannot change an entry, stop, position size, news decision, target, quote requirement or exit. The quote simulator still enforces the original rules at each tick.

## Coverage and results on December 16, 2026

The supplement extends the quote-quality warmup from December 24 to December 1, 2020. It adds 8,265,724 weekday ticks across the three feeds, including 5,465 eligible windows. The signal and trade intervals remain January 2021 through December 16, 2026 for MetaQuotes Demo and Exness Standard, and through August 31, 2026 for Dukascopy. The Dukascopy mirror ended in August and direct requests were rate limited. The Exness December files matched the original source hashes. No interpolated ticks, other-broker quotes or inferred heartbeat records were used.

The database contains 482,829 labeled quote windows and 8,769 phase 5 decisions, representing 4,150 pair, direction and timestamp combinations. The decision rows include 963 pivot candidates beyond the previous 7,806 adaptive observations. Labels and decision outcomes remain separate from the cutoff features.

| Feed | Pair | Orders | Closed | Net R | Peak-to-trough R |
| --- | --- | ---: | ---: | ---: | ---: |
| MetaQuotes Demo | AUDUSD | 53 | 13 | −0.357 | 2.791 |
| MetaQuotes Demo | GBPUSD | 57 | 24 | +6.890 | 1.900 |
| Exness Standard | AUDUSD | 16 | 3 | −1.559 | 1.559 |
| Exness Standard | GBPUSD | 22 | 7 | −1.849 | 3.074 |
| Dukascopy | AUDUSD | 17 | 3 | −2.080 | 2.080 |
| Dukascopy | GBPUSD | 12 | 1 | +2.000 | 0.000 |

Phase 4 issued 189 simulated orders. Phase 5 issued 177. Eleven prevented stale expirations and one skipped 1R stop explain the entire difference. The 16 profitable closes were unchanged. The sum of broker replays moved from +2.045R to +3.045R. This includes correlated observations across feeds and is not a portfolio return. No commission or additional slippage was assumed. These archives have been studied before.

On control orders excluding the design day, the mean squared probability error (Brier score, lower is better) was 0.2122 versus 0.2446 for the expanding historical clean rate over 187 scored decisions. Fill error was 0.1886 versus 0.2017 for the expanding historical fill rate over 128 scored decisions. Both benchmarks use only the same feed and pair. The research result depends on one avoided loss and needs independent forward validation.

## Reproduction

Use the existing phase 4 archives, [verified learning database](learning.md), MT5 MetaQuotes Demo history and original broker caches. Choose a fresh output directory. All commands run from the repository root in PowerShell.

```powershell
$py = '.\.venv\Scripts\python.exe'
$out = 'storage/runtime/midnight-quality-recheck'
$prior = 'storage/runtime/midnight-walk-forward-20261216'
& $py -m scripts.midnight_archive "$out/warmup/brokers-mt5" --start 2020-12-08 --end 2020-12-23
& $py -m scripts.midnight_exness storage/runtime/midnight-brokers-20261216/ticks "$out/warmup/exness" --start 2020-12-09 --end 2020-12-23
& $py -m scripts.midnight_dukascopy storage/runtime/midnight-v5-20261216 "$out/warmup/dukascopy" --start 2020-12-09 --end 2020-12-23
foreach ($feed in 'brokers-mt5','exness','dukascopy') {
    & $py -m scripts.midnight_walk_forward $feed $out --quality
    if ($LASTEXITCODE) { throw "Replay failed for $feed" }
}
& $py -m scripts.midnight_quality_import $out $prior
if ($LASTEXITCODE) { throw 'Verification or import failed' }
& $py -m scripts.midnight_quality_report $out
```

The loader utilities include seven or eight earlier days automatically. Each receipt pins the warmup, control rules, execution policy, decision ledger and window data. The importer verifies the original baseline and phase 4 comparison, reconstructs forecasts in session order and checks unchanged plans before an atomic insert. Replaying an identical import adds zero rows. A changed receipt under an existing run ID is rejected.
