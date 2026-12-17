# Midnight learning and walk-forward evaluation

See [phase 5 execution quality](execution-quality.md) for the follow-up study.

## Outcome

The new discovery path found 963 additional setup candidates across 9,170 broker, pair and day combinations. The existing risk policy rejected 941. The learning layer declined 14 for insufficient historical support. Of eight additional simulated orders, seven expired on stale quotes and one reached its target before entry. None filled.

The learned veto left all 181 existing admissions intact. Of those decisions, 164 lacked the minimum six similar prior closes. The other 17 did not meet both adverse-history conditions. All three policies recorded the same 52 closed trades, 16 wins, 36 losses and +2.045R summed across broker replays. This sum includes correlated feeds and is not a portfolio return. The archives provide no evidence of better realized performance or a reduction in losses. Keep the learning comparisons in research.

| Broker | Pair | Original admissions | With discovery | Closed | Wins | Net R | Maximum drawdown in R |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MetaQuotes Demo | AUDUSD | 52 | 56 | 13 | 3 | −0.357 | 2.791 |
| MetaQuotes Demo | GBPUSD | 58 | 61 | 25 | 10 | +5.890 | 2.744 |
| Exness Standard | AUDUSD | 19 | 20 | 3 | 0 | −1.559 | 1.559 |
| Exness Standard | GBPUSD | 22 | 22 | 7 | 2 | −1.849 | 3.074 |
| Dukascopy | AUDUSD | 18 | 18 | 3 | 0 | −2.080 | 2.080 |
| Dukascopy | GBPUSD | 12 | 12 | 1 | 1 | +2.000 | 0.000 |

Each row shows realized performance shared by all three policies. Drawdown uses the running sum of closed-trade R within one broker and pair. Quotes include bid/ask spreads. As in the baseline, commission and additional slippage are zero. Broker archives start January 1, 2021. MetaQuotes and Exness end December 16, 2026. Dukascopy ends August 31, 2026. Dates include sessions with missing data that cannot be traded.

## Phase 3 · Learn from earlier sessions

In **Forex → Market Terminal → Midnight FVG playbook → Adaptive Midnight**, select **Learned filter**. The evidence section shows the history size, nearby risk passes, comparable order fills and comparable closed returns. A stored adaptive run for the selected feed is required. Paper decisions remain available under **Original adaptive**.

The learner uses the verified 7,806-row adaptive study, which already covers the original 7,697 broker observations. It never appends the original study a second time. Each New York session uses a growing set of earlier days with outcomes resolved before that midnight. June 12, 2026 is excluded from training throughout. Replaying a historical decision in the app uses the same rule. The input study remains frozen to let different policies see identical prior evidence, including outcomes of trades a filter might later skip.

The nearest-neighbour model compares direction, range-reversal context, session time, relative volume, impulse body fraction, spread relative to risk, stop distance and gap relative to risk. Scaling is fixed. Fifty nearest observations supply descriptive risk-pass counts. Qualified attempts require squared distance below one, which also excludes opposite directions. The model shows the nearest 20 attempts and estimates return from at most eight similar closed trades. Rejected and unfilled setups never count as losses.

The filter vetoes a setup when at least six similar trades closed, at least 75% lost and their mean was −0.25R or worse. These are initial research choices. A lack of evidence preserves the original decision and cannot rescue any risk rejection.

## Phase 4 · Evaluate additional setups

Select **Learned filter + pivot setups**. An additional path looks for a local liquidity reclaim and the first close through a five-bar swing confirmed before the impulse. It requires M15 context, M3 gap confirmation and the same risk checks. A new pivot setup also requires at least 50 prior observations and three similar admitted attempts. The detector excludes existing decision times and previously consumed sweeps. A new admission can occupy only the existing simulator slot.

The common policy keeps the 0.5% risk cap, frozen plan, D1/H4 external targets, 1.5R minimum and 2R cap, stop buffer and distance limits, volume, displacement, direction, calendar, spread, quote freshness, market data integrity and quote-side execution rules. No learning result increases size or opens a live order.

## Reproduce

Use the pinned broker archives and the [phase 1–2 database](adaptive.md). Run from the repository root with a new output folder.

```powershell
$output = 'storage/runtime/midnight-replay-check'
foreach ($feed in 'brokers-mt5','exness','dukascopy') {
    .\.venv\Scripts\python.exe -m scripts.midnight_walk_forward $feed $output
    if ($LASTEXITCODE) { throw "Backtest failed for $feed" }
}
.\.venv\Scripts\python.exe -m scripts.midnight_walk_report $output
```

Each broker receipt records its archive pin, learner checksum and session ledger checksum. Baseline features, state and return must match the original learning database for every session. The report checks for changed plans, duplicate decisions and revived rejections. The summary CSV includes the entire period, results excluding the screenshot day and a 2025 onward slice excluding that day. All are retrospective walk-forward comparisons over previously studied archives. A genuinely unseen forward sample is still needed.

The changes CSV includes the replay query for every additional or changed decision. Append it to the TradeForge origin to open that decision at its original cutoff.
