# London reversal · selecting the sweep pair from H1 structure

21 December 2026 · **Research only. Both feeds failed validation.**

The structure rule correctly identified the sweep pair in many setups, yet five-year returns were lower than the fixed EUR/USD rule on both feeds. Drawdown fell on both. Both later three-year returns were negative. The original, filtered and structure observers are available separately in [Agents → Live AI](http://127.0.0.1:4180/?agentLive=1). None can submit orders.

## The 35 requested executions

Each row in the [35-case review](../../storage/research/market/ai-data/reversals/structure-review/cases.csv) includes the forecast, actual sweep, first-break decision, both fill flags, prices, time, excursions and outcome. See the [full 104-execution comparison](../../storage/research/market/ai-data/reversals/structure-review/all.csv) for the other trades. Counts refer to executions across overlapping feeds. They are not independent market events.

| Previously filtered group | Exness | Demo | Structure decision |
|---|---:|---:|---|
| Losses still taken | 5 | 5 | Forecast agreed and the sweep was reclaimed |
| Losses now skipped | 2 | 3 | Four unclear comparisons, one wrong pair |
| Excluded winners recovered | 3 | 1 | GBP/USD swept and reclaimed its previous H1 extreme |
| Excluded winners still too early | 3 | 9 | No full M5 pause at the first break |
| Excluded winners still missing the reclaim | 0 | 4 | GBP/USD had not reclaimed its previous H1 extreme |

**Remaining losses.** The 15 losses comprised 11 stops and four negative time exits. Twelve never reached +0.5R. The new comparison blocked four stops and one negative time exit, avoiding 4.38R of losses across the two ledgers. Of the ten losses it retained, eight still failed to reach +0.5R. Identifying the weaker or stronger pair before a sweep provides limited evidence about the size of the ensuing EUR/USD move.

**Excluded winners.** GBP/USD took its reference in 18 of 20. In 14 of those 18 cases it had already traded beyond that original reference during an earlier hour. Requiring fresh movement through the prior hour's extreme distinguishes a renewed sweep from a pair simply remaining beyond the old level. Twelve winners broke too early, including all four 3R targets. The eight remaining winners all featured GBP/USD sweeps. Four qualified and earned +3.81R in aggregate through time exits. The other four lacked a timely reclaim.

**Trade-offs outside the 35 cases.** The filter also dropped two previously retained winners worth +3.53R and admitted six other losses costing 5.27R. Assessing only the requested 35 would have overstated the improvement. The same setup can appear on both brokers, so the sums here explain ledger changes only.

## Decision at the first break

The structure version is an explicit decision rule. No predictive model was trained on these small samples. It trades EUR/USD only. GBP/USD is the comparison chart. All original data quality, H1 gap, CRT, session, first intrabar CISD, cost, freshness, exposure, 3R and validation checks remain in force, including one full M5 candle after the sweep candle closes. The first rejected break consumes the attempt.

1. Before the setup hour, take each pair's last three completed H1 candles. Use the median of those three high–low ranges to scale that pair's distances. Skip ambiguous or flat history.
2. For a long, compare the last close minus the displacement low and the last close minus the first open. For a short, use the displacement high minus the last close and the first open minus the last close. Divide each by the pair's scale. Negative distance means the prior close was already beyond the reference.
3. The pair with both the lower directional distance and lower directional move is expected to sweep. This favors relative weakness for a long and relative strength for a short. Ties or conflicting comparisons give no prediction. Both figures and the expected pair are visible under **Structure**.
4. At the first EUR/USD break, exactly that pair must have crossed its displacement reference while the other held. The sweeping pair must also have breached its previous hourly low for longs or high for shorts and returned inside that boundary by the break. The GBP/USD check uses the last fresh bid available through the break. Later quotes cannot rescue a rejection.
5. Simulate the original later executable EUR/USD quote, subject to the unchanged entry checks. Outcome information and post-entry excursions are used exclusively for review.

These choices were examined using the earlier development interval. The dates have been used in prior studies. This is exploratory evidence, with no claim of independent validation.

## Five-year comparison

Each feed covered 3,912 hourly windows from 21 December 2021 through 20 December 2026. The [filtered control](LONDON_REVERSAL_V3.md) reproduced all prior per-window decisions and identical CSV ledgers.

| Feed | Filtered trades / net | Structure trades / net | Higher costs | Drawdown, filtered → structure | Qualified months |
|---|---:|---:|---:|---:|---:|
| Exness | 15 / +3.14R | 17 / +2.91R | +1.37R | 3.61R → 2.40R | 0/36 |
| MetaQuotes-Demo | 14 / +0.82R | 15 / +0.44R | −1.21R | 4.37R → 3.61R | 0/36 |

| Feed | EUR/USD swept | GBP/USD swept | Later three years | Later with higher costs |
|---|---:|---:|---:|---:|
| Exness | 12 trades, +2.89R | 5 trades, +0.02R | 7 trades, −1.61R | −2.35R |
| MetaQuotes-Demo | 10 trades, +1.92R | 5 trades, −1.48R | 5 trades, −0.54R | −1.05R |

Of setups that already had valid SMT, passed the signal cost check and completed the M5 pause, Exness had 39 matching forecasts, four mismatches and four abstentions. Demo had 48 matches, three mismatches and seven abstentions. This conditional comparison excludes hours without qualifying SMT. It cannot measure unconditional prediction accuracy or the likelihood of a profitable trade.

Both feeds failed every qualification month. Annual diagnostic execution counts were 1, 3 and 3 on Exness and 1, 2 and 2 on demo versus 60 required. Peak calibration counts were two and five versus 100 required. No validation gate changed. No reversal model or order permission was promoted.

## Supplied chart

The separate December 21 demo replay forecast GBP/USD before the 08:00 UTC hour. GBP/USD had already closed below the original 1.27692 reference. It subsequently undercut the previous low of 1.27600 to 1.27582 and recovered to 1.27621 by the EUR/USD first break. EUR/USD held its 1.06686 reference at 1.06689. The simulated entry was 1.06752, stop 1.06688 and target 1.06948. The target was reached. This example is outside both historical studies and no paper trade was backdated.

## Reproduction

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --structure
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --structure --demo
.\.venv\Scripts\python.exe -m scripts.ai_reversal_review --structure
```

The [Exness report](../../storage/research/market/ai-data/reversals/london-reversal-4/27f236c1f0824336bb2e9065f1a79229/report.json) and [demo report](../../storage/research/market/ai-data/reversals/london-reversal-4/demo/7dd3cccf644042cab223a669269e7722/report.json) record source inventories, controls and checksums. The comparison replays the 104 prior executions with tick data cut off at the decision timestamp and checks them against the complete study. The independent observation worker uses `scripts.ai_reversal_live --structure`.
