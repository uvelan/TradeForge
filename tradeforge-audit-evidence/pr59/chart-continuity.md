# PR59 terminal chart continuity

The pre-fix baseline used the fetched change at 367556dd and the ordinary Terminal tabs. It froze real 13 November 2026 Dukascopy EURUSD and GBPUSD M5 BID candles in a paper-only application. The starting replay cutoff was 13:25 UTC and the second pane selection was GBPUSD at 13:15 UTC. Switching to Evidence, Watchlist or Journal disposed both Terminal chart instances, reset replay and cleared both selections. The original [baseline](before-continuity.json) and [before screenshot](before-chart.png) are retained.

After the fix, all three tabs hid the existing canvases without disposal or an additional replay request. Both charts retained their viewport, the same two instruments and M5 timeframe, along with the exact replay and candle selection. Pressing Alt+H, Shift+Right, Space, F, E or Escape away from the chart did not change its state. Next advanced once to 13:30 and Previous restored 13:25. A partially picked plan resumed at the stop prompt after leaving the chart, and active playback paused without advancing while away. Actual Watchlist Open chart navigated to the MT5 target and left the old replay. This checks the explicit navigation intent and uses archived prices for all replay claims. [After receipts](after-continuity.json) · [Restored chart](after-continued.png)

The durable genuine regression is in [t10-chart.spec.ts](../../frontend/comparison-e2e/t10-chart.spec.ts). Run it through the stock fixture with a disposable output directory.

```powershell
$env:TRADEFORGE_E2E_API_PORT = '8506'
$env:TRADEFORGE_E2E_UI_PORT = '4506'
$continuityOutput = Join-Path ([IO.Path]::GetTempPath()) ("tradeforge-t10-" + [guid]::NewGuid())
.venv/Scripts/python.exe -m scripts.verify_t10_chart --output $continuityOutput
```

The independent observer also exercises active playback, a partial plan and actual Watchlist navigation. Start `.venv/Scripts/python.exe tradeforge-audit-evidence/pr59/chart-server.py`, then run `node tradeforge-audit-evidence/pr59/chart-continuity.mjs after`. The observer only writes JSON and screenshots when passed an explicit output directory as its final argument.
