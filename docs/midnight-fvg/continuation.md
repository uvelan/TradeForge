# Midnight Phase 7 · Pullback and continuation research

**Keep the existing defaults.** Phase 7 reduced stale cancellations, but missed a 2R winner and avoided no losses. It is available for inspection under **Forex → Market Terminal → Midnight FVG playbook → Adaptive Midnight → Decision policy → Phase 7 · Continuation**. The comparison is read-only and cannot submit paper or broker orders.

See [Phase 8 market regimes and continuous learning](market-regimes.md) for the next comparison.

## What the replay shows

At the decision cutoff the model knows the completed candles and quotes through that instant. It compares observations from the same broker and pair that resolved before the current New York day. It retains one nearest example per prior session, up to 32, and requires 20 sessions to display each estimate. The two estimates can have different support.

- **Usable pullback** measures whether the entry side touched the planned limit in the next three minutes before a quote-age or spread violation. Its features are quote activity, quote age, spread relative to stop distance and executable distance from entry.
- **Continuation after touch** measures whether the executable exit side moved 0.5R in favor within 15 minutes after a usable touch, before a stop or a completed M3 close through the gap. The session close bounds the horizon. Features include gap width, impulse body, closing location within the final candle, retreat from the impulse and initial risk.
- **Entry score** multiplies the two estimates and displays the product on a 100-point scale. It is a price-behavior summary. It does not estimate net profit or the probability of a winning trade.

Labels come from historical price patterns, including rejected patterns with valid geometry and initial quote conditions. These are price observations only. A touch after an earlier cancellation cannot be counted as a trade. The study excludes truncated label horizons and the June 12, 2026 design examples from training. The actual simulator still enforces the five-second quote rule, calendar, spread, reward, volume, exposure, occupancy, invalidation and exit policies.

Phase 7 applies an extra veto when the one-sided Wilson upper estimate for a local rate is below its historical benchmark. This is an experimental rule. It is not a formal significance test. The estimates use four observations of smoothing at the historical rate. Existing decisions retain the Phase 5 policy when support is insufficient. Additional setups require the confirmation and spread-history checks, sufficient history and both rates at least as high as their historical benchmarks. No existing rejection can be promoted and no order can be repriced.

## Historical replay

The comparison covered 9,170 broker/pair sessions starting January 2021. Dukascopy ends August 31, 2026. MetaQuotes Demo and Exness Standard end December 16, 2026. Phase 5 was recomputed and checked against the immutable control records. The recorded training population supplied 6,869 price observations, 1,110 usable touches and 419 continuations. These are separate from executed trades.

| Broker | Pair | Phase 7 orders | Closed | Wins | Win rate | Net R | Max drawdown R |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MetaQuotes Demo | AUDUSD | 46 | 13 | 3 | 23.08% | −0.357 | 2.791 |
| MetaQuotes Demo | GBPUSD | 50 | 23 | 9 | 39.13% | +4.890 | 1.900 |
| Exness Standard | AUDUSD | 14 | 3 | 0 | 0% | −1.559 | 1.559 |
| Exness Standard | GBPUSD | 19 | 7 | 2 | 28.57% | −1.849 | 3.074 |
| Dukascopy | AUDUSD | 18 | 3 | 0 | 0% | −2.080 | 2.080 |
| Dukascopy | GBPUSD | 11 | 1 | 1 | 100% | +2.000 | 0.000 |

Of 177 Phase 5 admissions, the challenger skipped 22 unfilled orders and the winning GBPUSD short on November 25, 2026. It admitted four of the 20 additional setups. All four expired on stale quotes. This yielded 158 admissions, 50 closed trades, 15 wins and 35 losses. The 30.00% win rate compares with 31.37% in the control. The sum of R across overlapping feeds fell from +3.045 to +1.045. It is not a portfolio return. The simulator prices bid/ask spreads and assumes zero extra slippage and commissions.

The historical Brier score, where lower is better, was 0.1357 for usable pullbacks versus 0.1594 for the historical-rate benchmark over 171 scored cases. Conditional continuation scored 0.2770 versus 0.2588 over 35 scored touches. These checks use eligible Phase 5 patterns with observable labels and forecasts. No policy was promoted on these results.

## Independent evaluation and reproduction

The Phase 7 registration was written December 17, 2026 at 02:50:52 UTC, before that day's New York session. It binds the policy code, broker inputs and training data. Historical results are from previously studied archives. The first independent evaluation uses the separately registered Phase 6 capture and compares against the same Phase 5 control. The scorer checks broker, calendar, quote hashes, chronology and control outcomes. It writes a separate prospective ledger and leaves unavailable feeds pending.

The local one-time scoring worker begins checking for the existing capture at 15:35 IST on December 17 and checks for up to 30 minutes. The computer must remain available. The worker cannot place trades. Rerunning the report command below can pick up late first-session receipts. The per-broker scoring command advances subsequent days chronologically when matching captures exist.

```powershell
$py = '.\.venv\Scripts\python.exe'
$root = 'storage/runtime/midnight-continuation-20261217'
$source = 'storage/runtime/midnight-forward-20261217'
& $py -m scripts.midnight_continuation_report $root --capture-root $source
```

For a fresh historical study, choose a new output folder. Re-registering changes the first eligible prospective date.

```powershell
$root = 'storage/runtime/midnight-continuation-recheck'
& $py -m scripts.midnight_continuation $root register
foreach ($broker in 'brokers-mt5','exness','dukascopy') {
    & $py -m scripts.midnight_continuation $root $broker
    if ($LASTEXITCODE) { throw "Replay failed for $broker" }
}
& $py -m scripts.midnight_continuation_report $root
```

The API reads the original study by default. Set `TRADEFORGE_CONTINUATION_STUDY` to another verified study directory to inspect that study. The output files are `summary.csv`, `accuracy.csv`, `forecasts.csv`, `changes.csv` and `status.csv`. The actual future outcomes in the report files are for evaluation only.
