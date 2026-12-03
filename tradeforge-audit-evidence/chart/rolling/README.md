# IND-CANDLE-RANGE-THEORY-ROLLING

Normal Market Terminal → archived Dukascopy EURUSD BID M5 replay → Indicators & layers → Candle Range Theory. Froze Nov 13 2026 00:00–22:10 UTC in an isolated workspace. Chromium 159.0.8154.6, 1440×900 at 100% zoom. The input files, hashes and import metadata are in [isolated import receipts](../imports.json). H1 aggregated from M5, minimum penetration 0.01 price, forex-weekly schedule and remaining defaults. Fixed reference starts blank for the rolling variants. The control fixes it to 00:00 UTC, with cap two. These data use modeled bar-close availability.

The [chart-first reading](chart-first.md) was recorded before inspecting the payload. The [browser capture](rolling-browser-receipts.json) preserves each normal evaluate request, full response, actual attached range primitives and cutoff. All 27 capture requests returned HTTP 200. The active chart primitives matched the API projection at every sampled cutoff, including origin, bounds and midpoint. The cap replacement revisions were present in the packet and the plot showed the intended remaining active ranges.

| Replay cutoff UTC | Rolling cap 2, visible H1 origins | Rolling cap 3, visible H1 origins | Fixed at 00:00 |
|---|---|---|---|
| 00:55 | None | None | None |
| 01:00, 01:05 | 00:00 | 00:00 | 00:00 |
| 02:55 | 00:00, 01:00 | 00:00, 01:00 | 00:00 |
| 03:00, 03:05, 03:55 | 01:00, 02:00 | 00:00, 01:00, 02:00 | 00:00 |
| 04:00, 04:05 | 02:00, 03:00 | 01:00, 02:00, 03:00 | 00:00 |

| H1 origin UTC | Low | High | First releases at |
|---|---:|---:|---|
| 00:00 | 1.10475 | 1.10541 | 01:00 |
| 01:00 | 1.10519 | 1.10636 | 02:00 |
| 02:00 | 1.10564 | 1.10622 | 03:00 |
| 03:00 | 1.10576 | 1.10634 | 04:00 |

The first range appeared over its historical origin only when the H1 closed. Time-seeking before the eligible close showed no future range, and the active reference set changed on the H1 close rather than the next M5 candle. The chart makes the range and midpoint visible. The timestamp when the band became knowable, the H1 identity, exact limits and overlapping range ownership need the evidence drilldown or a prior screenshot.

[Off baseline](overlay-off-0100.png) · [No range at 00:55](rolling-2-0055.png) · [First eligible range 01:00](rolling-2-0100.png) · [Cap 2 at 03:00](rolling-2-0300.png) · [Cap 3 at 03:00](rolling-3-0300.png) · [Cap 3 at 04:00](rolling-3-0400.png) · [Fixed reference at 04:00](anchored-2-0400.png)

Reproduce with `node tradeforge-audit-evidence/chart/rolling/rolling.mjs rolling` against the retained isolated app. `verify.cjs` checks captured payload versus attached chart projection and writes the browser comparison summary. This does not establish strict recorded-arrival timing.

Previous from 04:05 to 04:00 then 03:55 restored the two earlier origins. Next reintroduced the replacement at 04:00 and retained it at 04:05. [Step log](boundary-step-observations.json) · [Rewound 03:55](step-previous-0355.png) · [Replayed 04:00](step-next-0400.png)
