# Saved Midnight workflows on incoming MT5 ticks

On December 9, 2026, Strategy Builder monitored the saved **Owner strict** and **Chart baseline** workflows against the connected MetaQuotes-Demo terminal. Each screenshot links to one workflow and pair. The [browser readback](browser.json) records the saved strategy ID and version, first and last tick, completed candles, candidate IDs and rule events for each row.

| Saved workflow | Strategy Builder capture | First → last tick (UTC) | Session ticks | First failed rule for each candidate |
| --- | --- | --- | ---: | --- |
| Owner strict | [GBP/USD](strict-GBPUSD.png) | 10:33:01.979 → 10:33:07.038 | 50,753 | Both lacked a verified calendar (`UNKNOWN_CALENDAR`) |
| Owner strict | [AUD/USD](strict-AUDUSD.png) | 10:33:06.735 → 10:33:08.912 | 32,924 | Both lacked a verified calendar (`UNKNOWN_CALENDAR`) |
| Chart baseline | [GBP/USD](baseline-GBPUSD.png) | 10:33:10.202 → 10:33:12.581 | 50,753 | Both breached the extreme recorded when the setup armed (`ARM_EXTREME_BREACHED`) |
| Chart baseline | [AUD/USD](baseline-AUDUSD.png) | 10:33:12.692 → 10:33:14.166 | 32,924 | One had no bound three-minute gap (`NO_BOUND_3M_GAP`), one breached the arm extreme (`ARM_EXTREME_BREACHED`) |

## How to verify a row

1. Open the screenshot for the pair and workflow. Match its candidates against the corresponding `samples` entry in the browser readback by `variant` and `symbol`.
2. Compare `first_tick.as_of` with `last_tick.as_of`. The receipt preserves the original UTC+05:30 offset. The timestamp advanced for all four runs. On strict GBP/USD the bid and ask stayed the same across the two samples. Both endpoints in every sample report MT5 as their source, with `stale` and `synthetic` both false.
3. Read `summary` for the session totals and `candidates[].events` for the rule decisions. Each run evaluated 100 closed three-minute bars and 20 closed fifteen-minute bars. The totals refer to each pair’s session history, so the same ticks appear under both workflows.

The capture was made at 05:33 New York time, after the 05:00 entry window closed. It verifies the live-date path, incoming quote freshness and the saved workflows’ decisions for the completed session. It does not demonstrate an in-window signal or fill. The receipt recorded no browser errors, and the post-run counts for trades, plan versions, paper events and operator decisions were all zero.

To repeat in the app, open **Strategy Builder → Midnight FVG**, select the saved workflow version, choose today’s New York date and the pair, and select **Start live MT5**. Compare successive quote timestamps, then repeat for the other pair and workflow. New ticks require a connected terminal and an active feed.

Captured on implementation commit `0f62a4b221c92906aaec81271053d7d4dcce720d`.
