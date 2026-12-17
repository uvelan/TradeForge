# Midnight Phase 8 · Market regimes and continuous learning

## Decision

Keep Phase 8 in research replay. Across 9,170 pair sessions it classified 8,769 decisions and reproduced every Phase 5 control record. No trade changed. Both policies placed 177 simulated orders, with 51 closes, 16 wins, 35 losses and a 31.37% win rate. Combined net R was +3.045 across overlapping feeds. The 113 stale cancellations remained in force.

The three volatile wins are three broker observations of one GBPUSD M15 retest on August 7, 2024 at 03:06 New York time. They account for all +6R of gross volatile wins. The sample does not establish that volatility predicts better performance.

| Regime | Observations | Orders | Closed | Distinct closed keys | Wins | Net R |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ranging | 6,836 | 160 | 45 | 37 | 13 | −1.808 |
| Volatile | 454 | 13 | 5 | 3 | 3 | +5.256 |
| Trending | 337 | 4 | 1 | 1 | 0 | −0.402 |
| Low liquidity | 1,119 | 0 | 0 | 0 | 0 | — |
| Unknown | 23 | 0 | 0 | 0 | 0 | — |

A distinct key represents a pair, direction and decision timestamp within that regime. The totals describe historical feed replays. They do not describe a diversified portfolio or independent trials. MetaQuotes Demo and Exness Standard cover January 2021 through December 16, 2026. Dukascopy stops August 31, 2026.

See [cross-broker confirmation, monitoring and paper validation](paper-validation.md) for the subsequent comparison.

## Inspect the evidence

In the Forex Midnight playbook, choose **Adaptive Midnight → Phase 8 · Market regime**. The replay shows the regime, direction, tick activity, price movement, directional efficiency and evidence from earlier sessions. No operator orders can be submitted in this view.

**Regime performance** opens a separate outcome report. Select broker, pair and historical or independent forward data. The setup table sorts by days with closed trades. The replay link favors a closed trade when one exists, then a placed order and finally a rejected pattern. The day count describes the selected sample. The replay itself excludes the current day from learning.

## Causal classification

The detector uses 20 closed M3 candles ending at the decision. The comparison window uses the same New York time on the preceding 20 weekdays for that broker and pair. The rules run in this order.

1. **Unknown** when the current hour is incomplete or fewer than 10 historical hours are usable.
2. **Low liquidity** when the current quote is missing, stale or wide, or tick count is below half its same-time median.
3. **Volatile** when the sum of the 20 candle ranges reaches 1.5 times the same-time historical median.
4. **Trending** when the absolute net move is at least 45% of the distance traveled along the opening price and subsequent closes.
5. **Ranging** otherwise.

These thresholds are initial research assumptions. The regime filter never revives a risk rejection or changes an entry, stop, target or position size. It abstains on unknown or low-liquidity regimes. Earlier checks had already blocked every such observation in the historical study.

The filter also abstains when the same broker, pair, regime and setup have closed control trades on at least eight distinct earlier days, fewer than one third won and total R is negative. Only 23 of the 177 orders had eight or more comparable days. No order met both adverse conditions. Earlier closed control trades remain observable when the challenger skips them. Rejections and non-fills are never counted as losing trades.

## What updates automatically

The registration binds source and training hashes and records the first unseen session. The underlying Phase 5 control stays frozen for independent comparisons. Regime evidence grows by replaying verified control outcomes before the next New York day. The June 12, 2026 design examples are excluded. Same-day, unresolved, duplicate, cross-feed and out-of-order learning are blocked.

The incremental collector reads the existing forward capture and ledger from a separate source directory. It checks the registration, archive digest, calendar, quote coverage and control outcomes. Both pairs for a broker publish together through a new, non-overwriting file. A missing broker day stays pending. Later days cannot jump the gap. Rerunning ingestion is safe. The collector never changes the source files or submits trades.

The current checkout uses a separate database containing only the six Midnight research tables copied from the source plus the normal empty application schema. Local directory junctions expose the historical broker and legacy replay archives for reading. No market archive, local database, runtime output or process configuration is part of the tracked code.

## Running a study

Use the repository Python environment, the verified broker archives and the Phase 5 research tables described in [execution quality](execution-quality.md). Choose an empty study root to register another run.

```powershell
$py = '.\.venv\Scripts\python.exe'
$root = 'storage/runtime/midnight-regime-recheck'
& $py -m scripts.midnight_regime $root register
if ($LASTEXITCODE) { throw 'Registration failed' }
foreach ($broker in 'brokers-mt5','exness','dukascopy') {
    & $py -m scripts.midnight_regime $root $broker
    if ($LASTEXITCODE) { throw "Replay failed for $broker" }
}
& $py -m scripts.midnight_regime_report $root
```

Set `TRADEFORGE_REGIME_STUDY` to point the research API at a different registered study. The default is `storage/runtime/midnight-regime-20261217`. The report creates summary, regime, setup, order and status CSV files in the study root.

To consume all available subsequent sessions in chronological order from an existing source, run the report with `--source`. Use `--watch` for polling every five minutes while the process runs. This consumes new verified captures and does not create them. The source must continue publishing both pairs. The separate `--first-session` mode is a bounded check starting at 05:05 New York and lasting up to 30 minutes. Only the bounded mode was started for December 17, 2026. Neither mode installs a recurring service.

```powershell
$source = 'storage/runtime/midnight-forward-20261217'
& $py -m scripts.midnight_regime_report $root --source $source
```
