# Forex and metals paper audit · 21 December 2026

The morning replay found **zero qualifying entries**. It used the frozen run `fabe03f3912646c49360fbf5f3e34928`, MetaQuotes-Demo history and the original simulated paper quotes. It did not fill orders retrospectively.

## What the live agent saw

From 10:28 through 11:52 UTC, 85 consecutive scans recorded 765 quotes. Each quote matched a broker tick by timestamp, bid and ask. The first 38 scans used the earlier policy. The three-chart runner started at 11:06 UTC. All 2,115 chart observations in its next 47 scans matched the reconstructed chart states. Today's labels were excluded from the prior-day correction.

Six chart setups reached the price area in those 47 scans. The table shows the best adjusted score after comparing all matching entry patterns. The score must meet the cutoff and exceed the rolling floor. Values use units of initial risk (R).

| UTC | Market | Charts | Replay result | Cutoff | Floor |
|---|---|---|---|---:|---:|
| 11:06 | Silver | M15 → M5 → M1 | No trained entry pattern | +0.0711 | +0.0608 |
| 11:10 | EUR/USD | H1 → M15 → M5 | CISD −0.0521 | +0.0150 | −0.0055 |
| 11:27 | EUR/USD | M15 → M5 → M1 | No trained entry pattern | +0.0150 | −0.0055 |
| 11:47 | Gold | H1 → M15 → M1 | CISD −0.0917 | +0.0214 | +0.0382 |
| 11:50 | Gold | H1 → M15 → M5 | FVG −0.0401 | +0.0214 | +0.0382 |
| 11:51 | GBP/USD | M15 → M5 → M1 | No trained entry pattern | +0.0150 | −0.0055 |

Two H4 combinations per instrument lacked three complete higher candles before confirmation because the required history crossed the weekend. All nine instruments had complete minute coverage from midnight through the replay. The agent did not fill missing candles or substitute an untrained entry. The earlier session also had no passing three-chart candidate when replayed with the recorded quotes.

## Changes and limits

At 11:47 UTC the original gold selection retained the breakout score of −0.1067R before comparing adjusted scores. The corrected ranking preferred CISD at −0.0917R. At 11:50 the same change preferred FVG at −0.0401R over the recorded −0.0544R. All four scores failed. A separate regression test showed that a longer hold could also mask a shorter admissible hold near the session close. That case did not cause the morning result.

Version 2 retains all matching patterns until adjustment, checks time remaining before final selection, and records why a completed chart did not reach scoring. No training, validation or execution thresholds changed. The recorded history remains intact. These findings cover observed decision times and do not establish future performance.

## Live verification

The new worker recorded the 11:54 UTC scan with no missing minute at handover. GBP/USD reached a short M15 → M5 → M1 fair value gap setup. The opening spread was four price increments and two increments were reserved for slippage. Six divided by the 39-increment risk distance was 15.38%, above the unchanged 15% cap. The worker recorded `COST_LIMIT` and the Agents API returned that reason. The book still showed zero fills across 88 consecutive scans through 11:55 UTC.
