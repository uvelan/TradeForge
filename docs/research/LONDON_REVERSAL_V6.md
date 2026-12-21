# Can London momentum last to 3R?

21 December 2026 · **Failed validation on both feeds.** The historical forecast ranked the only 3R hit highest among the 12 scored pace entries. A time-of-day comparison also ranked it highest. The new entry rule rejected every setup, including that winner. There is no trading return to estimate for this version.

[Agents → Live AI → Persistence](http://127.0.0.1:4180/?agentLive=1) shows the read-only comparison. The separate momentum paper book continues to run. No prior gate was relaxed or replaced.

## The five remaining losses

These are executions of the [3R pace strategy](LONDON_REVERSAL_V5.md). Pace is the slower of the five- and ten-minute speeds divided by the speed required at the break. Best R uses the executable exit side after costs, up to and including the actual exit. Hits and stops are counts out of 100 earlier matched sessions. The balance expired on time.

| UTC date and time | Feed | Side | Pace | Best R | Exit R | Hits / stops | What happened |
|---|---|---|---:|---:|---:|---:|---|
| 24 Apr 2023 08:26 | Demo | Short | 1.44× | +0.29 | −1.00 | 9 / 55 | Peaked after four minutes, stopped around minute 22 |
| 29 Aug 2024 07:23 | Demo | Long | 1.38× | +0.26 | −1.01 | 1 / 18 | Made little progress in 35 minutes, then stopped |
| 29 Aug 2024 07:24 | Exness | Long | 1.37× | +0.18 | −1.01 | 0 / 15 | Same episode, slightly later break, same reversal |
| 17 Jan 2025 09:21 | Exness | Short | 1.31× | +0.87 | −0.59 | 2 / 42 | Peaked near minute 26 and gave back the move before timeout |
| 30 Oct 2025 06:50 | Demo | Long | 1.36× | −0.05 | −1.00 | 2 / 56 | Never profitable at an executable price, stopped after 12 minutes |

The five losses cost **4.60R** across four market dates. All five had ample recent speed at entry. Four failed to reach +0.5R. None of the four stopped trades subsequently reached its original target by the original deadline. These paths show a lack of follow-through. They cannot establish the underlying market cause.

## The seven excluded winners

These are profitable [Structure](LONDON_REVERSAL_V4.md) trades that the pace rule filtered out. **All seven timed out below 3R.** The positive time exits totaled **+5.25R** across five dates. Recovering that profit and predicting full targets are different objectives.

| UTC date and time | Feed | Side | First veto | Best R | Time exit R | Hits / stops | What happened |
|---|---|---|---|---:|---:|---:|---|
| 14 Jan 2022 07:45 | Exness | Long | 5m pace | +0.29 | +0.05 | Insufficient | Only 5 eligible dates. Price went roughly 0.79R against entry |
| 14 Jan 2022 07:45 | Demo | Long | 5m pace | +0.35 | +0.10 | Insufficient | Only 15 eligible dates. Same late recovery |
| 29 Sep 2022 07:26 | Exness | Short | 5m pace | +1.19 | +0.76 | 2 / 22 | Peaked in 12 minutes and faded |
| 3 Feb 2025 08:16 | Exness | Long | 10m pace | +1.82 | +1.57 | 1 / 20 | Initial speed was 97% of required pace. Peaked around minute 18 |
| 22 May 2025 08:30 | Demo | Short | 10m pace | +2.26 | +2.13 | 0 / 33 | Strongest excluded move, still 0.74R short |
| 4 Feb 2026 07:21 | Exness | Long | 10m pace | +1.07 | +0.28 | 7 / 60 | Almost stopped at −0.93R. Best price near minute 51 |
| 4 Feb 2026 07:21 | Demo | Long | 10m pace | +1.14 | +0.35 | 7 / 60 | Similar late recovery from −0.89R |

[12 cases](../../storage/research/market/ai-data/reversals/persistence-review/cases.csv) · [All 32 Structure executions](../../storage/research/market/ai-data/reversals/persistence-review/all.csv) · [File receipts and scores](../../storage/research/market/ai-data/reversals/persistence-review/audit.json)

The CSV preserves the Structure exit even for blocked trades. The decision and pace_filled fields refer to the previous rule. The history fields describe the estimate at the first break. The persistence fields show the final decision. The feeds overlap, so combined counts and R totals describe simulations rather than independent trades or portfolio returns.

## Forecast before entry

1. Keep the H1 FVG, EUR/USD versus GBP/USD SMT, CRT sweep and reclaim, full M5 pause, first intrabar CISD break and pace checks. Score pace vetoes for analysis only. Never revive a rejected break.
2. Take one observation per completed weekday in the preceding 365 calendar days, on the same feed at the same offset from the project's daylight-saving-adjusted London open. Exclude missing or stale data. Use the 100 closest dates by mean absolute difference scaled by each feature's historical interquartile range. With fewer than 100, abstain.
3. Match EUR/USD midpoint changes over one, five and ten minutes, GBP/USD changes over five and ten minutes, both pairs' ten-minute movement magnitudes, EUR/USD directional efficiency and spread. Use the actual triggering EUR/USD quote. Historical comparisons are price paths, not necessarily other reversal setups.
4. Transfer the proposed trade's executable distance to the stop and cost-adjusted 3R target to each historical path, using the same remaining time to the fixed deadline. Track the first barrier hit using bids for longs and asks for shorts. Count time exits separately. Include spread, adverse execution, stop slippage and the existing higher-cost scenario in the return estimate.
5. Require three times the target count to exceed the stop count and the mean return under higher costs to be positive. Recheck the frozen set of dates at the next executable quote. These are additional experimental entry criteria. The matching window, feature set and sample size are design choices. The frequencies are uncalibrated.

## Five-year replay

21 December 2021 through 20 December 2026, 3,912 hourly windows per feed. Both prior control ledgers and full attempt logs matched their saved files. A separate replay truncated each current stream at the break and reproduced all 50 historical assessments, including pace vetoes. The offline spread report previously subtracted the entry bid from the exit ask. Correcting this to the exit bid changed only that column in the rebuilt reviews. All trade outcomes were unchanged.

| Feed | Prior trades / net R | Breaks passing pace | Weak historical support | Insufficient history | New fills | Qualified months |
|---|---:|---:|---:|---:|---:|---:|
| [Exness](../../storage/research/market/ai-data/reversals/london-reversal-6/9415bd82f41a45c59d4e634a214c45f6/report.json) | 8 / +4.07 | 10 | 9 | 1 | 0 | 0/36 |
| [MetaQuotes-Demo](../../storage/research/market/ai-data/reversals/london-reversal-6/demo/20041758817249fe88bde82a382abafd/report.json) | 6 / +2.60 | 10 | 8 | 2 | 0 | 0/36 |

Twenty breaks passed pace at the trigger. Only 14 had filled under the prior execution rules. Of those 14, twelve had weak support and two lacked enough history. The filter lost all nine winners along with the five losses. The sole 3R hit on 22 May 2023 had 19 prior targets, 70 stops and 11 time exits. Its mean stressed return was −0.27R. Even that highest-ranked setup failed both criteria.

Walk-forward validation still requires 100 training and 100 calibration observations, at least 60 annual trades across 36 dates, eight trades in each quarter-sized block and three positive blocks. Exposure, stressed return, confidence, drawdown, data quality and all three annual evaluations remain unchanged. Further filters alone cannot supply the missing observations.

## Does matching improve forecasts?

Brier score measures mean squared error for a 3R hit before stop or timeout. Lower is better. The comparison uses the entire eligible history at the same clock offset and identical proposed barriers. On the 12 pace entries with sufficient history, the matched score was 0.05673 versus 0.05701. Only one target hit makes that difference inconclusive.

A separate diagnostic took one observation 90 minutes into each London session from 22 December 2023 through 20 December 2026. Direction followed the prior ten-minute move and the stop sat beyond its price extreme. Each observation was scored before adding its day to history. These probes have different setup conditions and received zero strategy validation credit.

| Feed | Usable observations | Targets | Matched Brier | Same-time Brier |
|---|---:|---:|---:|---:|
| [Exness](../../storage/research/market/ai-data/reversals/london-reversal-6/diagnostics/9415bd82f41a45c59d4e634a214c45f6/probes.json) | 755 | 83 | 0.09615 | 0.09535 |
| [MetaQuotes-Demo](../../storage/research/market/ai-data/reversals/london-reversal-6/demo/diagnostics/20041758817249fe88bde82a382abafd/probes.json) | 744 | 98 | 0.11082 | 0.11049 |

Matching performed slightly worse on both feeds. These dates have been examined in earlier development. The result is exploratory. A reliable improvement would require new, unseen reversal examples.

**Separate reference case** · The 21 December 2026 demo break at 08:22:26.521 UTC reached 3R under Structure. Ten-minute pace was 0.275 pips/min against 0.329 required. Of 254 usable dates the 100 closest gave six targets and 46 stops with a mean −0.159R under higher costs. Both checks missed this winner. It is outside the study window.

## Reproduce locally

Run the following after the [pace review](LONDON_REVERSAL_V5.md) with the same frozen archives.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --persistence
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --persistence --demo
.\.venv\Scripts\python.exe -m scripts.ai_reversal_review --persistence
.\.venv\Scripts\python.exe -m scripts.ai_reversal_calibration
.\.venv\Scripts\python.exe -m scripts.ai_reversal_calibration --demo
```

The separate observer runs with `scripts.ai_reversal_live --persistence`. It has no broker order authority and writes only its own shadow state.
