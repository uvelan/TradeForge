# Midnight V6 · Screenshot reference model

V6 identified the three June 12 patterns on all three archived feeds. One of those nine observations qualified and none filled. Across the full backtest, only MetaQuotes had a positive result. This is research evidence for a broker-sensitive hypothesis. It does not establish a reliable trading edge.

## What the images establish

The two shorts show a bearish M15 imbalance and an M3 gap after price returns to it. The AUDUSD buy reverses below the earlier range, with the bearish M15 gap still overhead. The printed entries, stops and targets describe manual plans. The images do not specify a mechanical pivot algorithm, order activation time, tick volume, news policy or broker execution.

## Mechanical interpretation

In the Midnight FVG playbook choose **Midnight v6 · M15 retest and M3 reversal** and a verified broker archive. The internal name is `reference`. Like V5 this is a historical comparison and replay workflow. It has no live order integration. Changing the post-session drawing cannot create a signal.

- Use complete bid bars from midnight through 05:00 New York. Freeze the pre-02:00 range and scan from 02:00. Stop at the first missing minute. Use only M15 gaps already established at the sweep open. A completed M15 close through the far edge before that point retires the zone.
- A direct retest requires a sweep candle intersecting the M15 gap and a rejection back through the near edge on the corresponding side of midnight within 15 minutes. In a reversal, an earlier gap rejection must precede a sweep beyond the opposite pre-02:00 range extreme. Confirmation stays on the original rejection side of both midnight and the gap. Apply symmetric rules to buys and sells.
- Require a local extreme beyond the prior five M3 bars and reclaim by confirmation. Freeze the last opposite candle in the five bars preceding the middle of a three-candle M3 gap. The first close through its wick must be on the impulse or confirmation bar. A later wick beyond the sweep extreme blocks admission. Allow at most one decision per side and sweep. The setup becomes visible only when the third M3 bar closes, before 05:00.
- Use the near edge for a potential limit and five points beyond the sweep for the stop. Require the V5 nearest untouched external D1 or H4 target and at least 1.5R of room. I capped the target at 2R because two drawings use 2R and the third gives no repeatable rule for 2.575R. Risk is one initial stop distance, denoted R.

### Safeguards

V6 keeps the completed H1 bias, calendar clearance with 30-minute exclusions, maximum five-second quote age, 15-point spread ceiling, 25% spread-to-risk ceiling, 200-point maximum stop distance, 0.5% model risk budget and 1,000-unit sizing steps. Breakout volume must exceed both the prior 20-bar median and the same broker's same-slot median over 20 earlier weekdays with at least ten usable observations. Displacement, overlap and verified prior-day reconstruction follow V5. Missing D1 data cannot provide a D1 target. A verified H4 target remains eligible.

Only a qualified case can enter the shared bid/ask simulator. It enforces pair occupancy, 1 ms activation delay, cancellation on stale quotes, excessive spread, news or target exhaustion, thesis invalidation, stop and time exits. The model includes recorded spreads with zero additional slippage and commission. Paper overrides cannot substitute new V6 levels or raise risk above 0.5%.

## June 12, 2026 validation

The detector uses broker ticks, history and the calendar. Screenshot values enter only the separate audit. A match requires the same pair, side and M3 impulse bar plus overlap with both marked gap ranges. The audit rebuilt gap bounds and checked the break close from raw bid ticks. Truncating each feed one second before confirmation removed the setup. Replaying only through confirmation reproduced the full-session decision evidence.

| Pattern | Confirmed NY | Image entry | MetaQuotes edge | Exness edge | Dukascopy edge |
|---|---|---:|---:|---:|---:|
| GBPUSD sell | 02:36 | 1.34059 | 1.34057 | 1.34055 | 1.34056 |
| AUDUSD sell | 02:21 | 0.70360 | 0.70355 | 0.70356 | 0.70353 |
| AUDUSD buy | 03:48 | 0.70252 | 0.70242 | 0.70240 | 0.70239 |

The GBPUSD sells hit the news blackout. The AUDUSD sells failed trailing volume and displacement. The AUDUSD buy failed trailing volume on Exness and Dukascopy. MetaQuotes accepted its limit, then cancelled it because quotes went stale. Dukascopy also produced one additional GBPUSD short pattern at 04:33, outside the screenshot window. It lacked a target.

These are development examples. I revised zone expiry and reversal direction after checking the first pass against these charts. These checks show how the implementation fits the examples. Generalization remains unproven. The original FP Markets and OANDA ticks were unavailable. I used MetaQuotes-Demo, Exness Standard and archived Dukascopy.

### Open the broker replays

These links require the local TradeForge app and its pinned archives. Each opens at confirmation. Advance the replay to inspect any later cancellation.

- MetaQuotes · [GBPUSD short](http://127.0.0.1:4180/?midnight=GBPUSD/2026-06-12/reference&case=11caec15bb4d64cc1fa7&at=1781246160&run=e80a53ac1a4a3d7883007a44c126e4d9b2f111b01cdd696f3d74362b40265b75) · [AUDUSD short](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=d069509d339d53f736f3&at=1781245260&run=e80a53ac1a4a3d7883007a44c126e4d9b2f111b01cdd696f3d74362b40265b75) · [AUDUSD long](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=a27ae5e92c4568d25079&at=1781250480&run=e80a53ac1a4a3d7883007a44c126e4d9b2f111b01cdd696f3d74362b40265b75)
- Exness · [GBPUSD short](http://127.0.0.1:4180/?midnight=GBPUSD/2026-06-12/reference&case=11caec15bb4d64cc1fa7&at=1781246160&run=dfc131f8698165828303ca8036ac29236fc98bce2b6893a97822d1abcb101058) · [AUDUSD short](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=d069509d339d53f736f3&at=1781245260&run=dfc131f8698165828303ca8036ac29236fc98bce2b6893a97822d1abcb101058) · [AUDUSD long](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=a27ae5e92c4568d25079&at=1781250480&run=dfc131f8698165828303ca8036ac29236fc98bce2b6893a97822d1abcb101058)
- Dukascopy · [GBPUSD short](http://127.0.0.1:4180/?midnight=GBPUSD/2026-06-12/reference&case=11caec15bb4d64cc1fa7&at=1781246160&run=d03522370807151cd9654703356c2f52147afa1999499acc00c566a73d98a0b9) · [AUDUSD short](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=d069509d339d53f736f3&at=1781245260&run=d03522370807151cd9654703356c2f52147afa1999499acc00c566a73d98a0b9) · [AUDUSD long](http://127.0.0.1:4180/?midnight=AUDUSD/2026-06-12/reference&case=a27ae5e92c4568d25079&at=1781250480&run=d03522370807151cd9654703356c2f52147afa1999499acc00c566a73d98a0b9)

## Full archive results

Each cell gives orders / fills / net R for both pairs. A dash indicates no realized return. All versions ran on the same inputs within each feed. MetaQuotes and Exness cover January 1, 2021 through December 16, 2026, with Exness quotes ending December 15. Dukascopy ends August 31, 2026. Missing sessions stay in the ledger. The V1–V5 session and candidate records match the previous V5 comparison byte for byte on all three feeds.

| Workflow | MetaQuotes | Exness | Dukascopy |
|---|---:|---:|---:|
| V1 Strict | 0 / 0 / — | 0 / 0 / — | 0 / 0 / — |
| V2 Sequential | 0 / 0 / — | 0 / 0 / — | 0 / 0 / — |
| V3.1 External | 3 / 1 / −0.187 | 0 / 0 / — | 1 / 0 / — |
| V4 Context First | 3 / 2 / +1.416 | 2 / 0 / — | 4 / 0 / — |
| V5 Normalized | 3 / 2 / +1.416 | 1 / 0 / — | 4 / 0 / — |
| V6 Reference | 109 / 37 / +3.812 | 42 / 10 / −3.408 | 26 / 4 / −0.080 |

### V6 by pair

| Feed | Pair | Complete / scheduled | Patterns | Orders | Fills | Wins | Net R |
|---|---|---:|---:|---:|---:|---:|---:|
| MetaQuotes | GBPUSD | 1,523 / 1,554 | 1,475 | 60 | 25 | 9 | +3.853 |
| MetaQuotes | AUDUSD | 1,523 / 1,554 | 1,406 | 49 | 12 | 3 | −0.041 |
| Exness | GBPUSD | 1,236 / 1,554 | 1,093 | 23 | 7 | 2 | −1.849 |
| Exness | AUDUSD | 1,321 / 1,554 | 1,298 | 19 | 3 | 0 | −1.559 |
| Dukascopy | GBPUSD | 1,275 / 1,477 | 1,197 | 12 | 1 | 1 | +2.000 |
| Dukascopy | AUDUSD | 1,305 / 1,477 | 1,228 | 14 | 3 | 0 | −2.080 |

The strongest full-sample result was GBPUSD on MetaQuotes. AUDUSD lost on every feed. The dominant cancellation reason after qualification was stale quotes, with 67 MetaQuotes, 30 Exness and 17 Dukascopy cancellations.

### Matched sample

There were 1,697 shared pair-days with complete M3 bars and known calendar decisions throughout the scan, including 889 AUDUSD and 808 GBPUSD. V1–V3 had no fills. V4 and V5 each closed two MetaQuotes trades for +1.416R and none on the other feeds.

| V6 feed | GBPUSD fills / net R | AUDUSD fills / net R | Combined fills / net R |
|---|---:|---:|---:|
| MetaQuotes | 15 / +3.294 | 9 / +2.203 | 24 / +5.497 |
| Exness | 6 / −0.849 | 3 / −1.559 | 9 / −2.408 |
| Dukascopy | 1 / +2.000 | 2 / −1.213 | 3 / +0.787 |

Excluding June 12 leaves realized results unchanged. Only 21 shared pair-days also have complete prior-day evidence on all feeds. That subset yielded one V6 fill on MetaQuotes for −0.433R. Broker samples overlap and cannot be pooled as independent observations.

## Reproduction

Use an empty output directory per broker or omit `--out` for a fresh installation to register `comparison-v6` in the playbook. The audit reads the default V5 and V6 comparison directories, including receipts.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.midnight_compare --v6 --data storage/midnight-history/brokers-mt5 --start 2021-01-01 --end 2026-12-16
.\.venv\Scripts\python.exe -m scripts.midnight_compare --v6 --data storage/midnight-history/exness --start 2021-01-01 --end 2026-12-16
.\.venv\Scripts\python.exe -m scripts.midnight_compare --v6 --data storage/midnight-history/dukascopy --start 2021-01-01 --end 2026-08-31
.\.venv\Scripts\python.exe -m scripts.midnight_reference_audit storage/runtime/midnight-v6-20261216
~~~
