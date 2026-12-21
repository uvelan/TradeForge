# EUR/USD London reversal · 21 December 2026

This is the original v1 baseline. See the [v2 history repair and replay](LONDON_REVERSAL_V2.md) for the current detector, commands and results.

**Validation failed on both feeds.** The [Live AI tab](http://127.0.0.1:4180/?agentLive=1) shows this independent observer beside the existing momentum model. It records hypothetical outcomes only. It cannot place broker orders, change model eligibility or write momentum paper trades.

## Fixed rules

This is a mechanical strategy. The 2R momentum model is unchanged. Its scores are not used to authorize a different 3R exit policy.

- Trade direction can be long or short on EUR/USD. Use GBP/USD as the SMT comparison. The existing CRT London session runs from 02:00 to 05:00 New York wall time. It uses the project's daylight saving clock. One attempt per H1 window.
- Look back up to 12 completed hourly candles. Use the newest intact three-candle gap in each direction. For a long, the middle body rises and the third low exceeds the first high. Invert for shorts. Reject gaps closed through on the far side. Do not bridge missing minutes on either feed.
- Compare the developing hour's low to the middle gap candle's low for both pairs. For shorts, compare highs. Exactly one pair must take its reference extreme and the other must hold. Only ticks known by the break count.
- CRT requires an opposing M5 candle that sweeps and closes beyond the preceding hour's extreme while intersecting the gap. Its open sets the CISD level. Arm after that sweep candle closes. Enter on the first strict intrabar bid break of that level back inside the prior H1 range. No wait for the breaking M5 candle to close. A failed first break, invalidation or end of the hour cancels the attempt.
- Stop one price increment beyond the sweep. Use a later tick, long at ask and short at bid, plus one adverse increment. Reject stale fills, a price back through the level, costs above 15% of the distance or a spread above 1.75 times the past hour's mean. The fill must occur within ten seconds and the decision minute. In forward mode it must also follow actual observation.
- Risk includes the adverse exit increment. The 3R target includes enough distance for that cost. Stops can slip. The M5 holding limit remains 60 minutes, so positions can time out before either price is reached. The existing FX session, exposure, cooldown and loss limits apply within the separate simulation.

The lookback, reference candle, sweep definition, stop buffer and same-hour expiry are implementation choices based on the supplied example. They were fixed before measuring outcomes. The strict coverage rule can exclude visually plausible patterns.

## Historical evidence

Both archives cover 21 December 2021 through 20 December 2026. Each replay examined 3,912 hourly windows on 1,304 weekdays. The same dates across feeds overlap and cannot be pooled as independent trades. Results below are diagnostic simulations, including periods that failed qualification.

| Feed | Trades | 3R targets | Stops | Time exits | Net R | Higher costs R | Max drawdown R |
|---|---:|---:|---:|---:|---:|---:|---:|
| Exness Standard | 7 | 0 | 3 | 4 | −0.67 | −1.54 | 3.00 |
| MetaQuotes-Demo | 26 | 4 | 18 | 4 | −4.61 | −9.60 | 9.39 |

In 2,295 Exness windows and 951 demo windows, no intact gap was available and the full history was incomplete. These counts do not imply that every missing minute hid a valid trade. Another 1,017 and 1,515 windows respectively had no qualifying sweep. Both ledgers had zero unpriced exits. The first eligible tick, direction, fill time, cost arithmetic and 3R price were checked separately from the signal.

The shared 36-month walk-forward calendar reserves the last three years. Each month must first qualify using earlier data. The quarterly training and 90-day calibration samples must each contain 100 examples. The largest calibration samples contained just two Exness examples and three demo examples. No model was fitted to those samples. Neither feed qualified in any month.

| Test year beginning | Exness diagnostic trades | Demo diagnostic trades | Required trades per year |
|---|---:|---:|---:|
| 22 Dec 2023 | 0 | 3 | 60 |
| 21 Dec 2024 | 3 | 2 | 60 |
| 21 Dec 2025 | 1 | 4 | 60 |

The original annual checks also require 36 distinct days, at least eight trades per quarter, three profitable quarters, no unpriced exits and positive scores after stress, uncertainty and concentration penalties. The full drawdown limit is 10R. Zero qualified trades means there is no validated return estimate.

## Supplied London example

The 21 December 2026 case was outside both test archives. The demo feed had 59 recorded minutes in the Sunday 22:00 UTC candle. The automatic detector returned incomplete H1 history. No data were synthesized.

As a separate component check, supplying the marked H1 context reproduced the divergence and the M5 sweep. The demo sweep candle opened at 1.06747, one increment below the FXCM label. The first later bid above the demo level occurred at 08:22:26.521 UTC. The next-tick simulated entry was 1.06752, stop 1.06688 and cost-adjusted target 1.06948. That target was reached at 09:13:58.240 UTC. This manually supplied context did not enter either performance result or the paper ledger.

## Original local operation

Use the project virtual environment. The observer runs independently, with one process per shadow ledger. The separate paper runner continues with its original controls.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study
.\.venv\Scripts\python.exe -m scripts.ai_reversal_study --demo
.\.venv\Scripts\python.exe -m scripts.ai_reversal_live
.\.venv\Scripts\python.exe -m scripts.ai_reversal_live --stop
```

The last command stops only the reversal observer. Outside London the observer waits for the next session and tracks any pending outcomes. A worker restart does not backdate entries. The first demo study required a same-feed capture for 18 December 2026, cached separately with a checksum. The two run directories under `storage/research/market/ai-data/reversals/london-reversal-1` hold the source inventory, attempts, qualified and diagnostic CSVs and the 36 fold decisions.

- Exness run `f062ed7fa777479090ed86ba123d0c19`
- Demo run `demo/d1df14b930de4f419c68aef631b820b7`
