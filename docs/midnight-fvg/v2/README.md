# Midnight FVG owner review

**The calendar cleared 957 of 1,895 strict candidates. None met all the frozen entry rules.** News blocked 36 candidates, and 902 lacked sufficient contemporaneous calendar coverage. The chart-baseline workflow placed 110 modeled orders and closed 93 trades. Its 28 previously examined held-out closes returned **−1.03474R**. Every original session and candidate field reconciled to v1.

| Verify | Evidence |
|---|---|
| Shared paper occupancy | [Seven real HTTP scenarios, timestamps, saved plans and write counts](operator/README.md#shared-operator-occupancy) · [before](operator/http-before.json) · [after](operator/http-after.json) |
| Manual journal chart | [AUDUSD before](operator/browser-before/4f242f7001569256d0fa-M3-final.png) · [same chart after](operator/browser-after/4f242f7001569256d0fa-M3-final.png) · [mechanical comparison](operator/browser-after/4f242f7001569256d0fa-M3-comparison.png) · [filled GBP control](operator/browser-after/4697798064b568e4d124-M3-final.png) |
| Calendar in batch, replay and journal | [GBP GDP before/after](calendar-panel/README.md) · [real calendar and CLI/HTTP readbacks](historical-calendar-http.json) · [separately labelled wiring fixtures and restart](fixture-calendar-replay.json) |
| Data and replication | [Source and acquisition record](provenance/README.md) · [normalized schedule](calendars/ff-weekly.json) · [coverage by pair and split](approved/calendar-coverage.json) · [exact commands](reproduce.md) |
| Frozen receipts | [Original v1](../run-v1/receipt.json) · [v2 control](control/receipt.json) · [v2 calendar](approved/receipt.json) · [field-by-field reconciliation](control-reconciliation.json) · [pre-score commit](https://github.com/uvelan/TradeForge/commit/c68ebf0b49e0edce97ee504a6fe1c556bab716d7) |
| Review and checks | [Independent verdict](review/verdict.md) · [blind locks](review) · [verification commands](checks.md) · [PR checks for the current delivery](https://github.com/uvelan/TradeForge/pull/60/checks) |

## Check a decision by hand

On June 8, GBP/USD case `9943bf8fd1e2e68f4cf1` passed the news, spread, bias, sweep, reaction, volume and displacement checks. The short entry of **1.33269** and stop of **1.33313** risked 44 points. The nearest structural target, the Asian-session low at **1.33251**, offered 18 points. The ratio was **18 / 44 = 0.4091R**, below the frozen 1.5R minimum. No order was placed. The chart, gate history and computed prices are visible at the same decision boundary. [Decision chart](calendar-panel/GBPUSD-2026-06-08-structural-target.png) · [Open pinned TradeForge replay](http://127.0.0.1:4187/?midnight=GBPUSD/2026-06-08/strict&case=9943bf8fd1e2e68f4cf1&at=1780900560&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad)

For an actual modeled fill, compare the two September 22 AUD/USD plans. The archived ask reached the mechanical limit of 0.71124. The operator’s saved limit was 0.71080 and never filled. Both plans reopen at 04:54 New York. The isolated owner preview contains this journal entry and the June 3 filled manual control. [Open saved AUD decision](http://127.0.0.1:4187/?midnight=AUDUSD/2026-09-22/baseline&case=4f242f7001569256d0fa&at=1790067240) · [Compare quote rows and chart markers](operator/README.md) · [Every trade with its chart, decision, fill and exit](trades.md)

## Coverage

The original study has **522** pair-sessions from December 1, 2025 through November 30, 2026. The approved calendar uses **325 of 388** indexed archival captures spanning **45 distinct reporting weeks including warm-up**. There are 394 normalized timed high-impact event revisions, including withdrawals. Of the 325 accepted captures, 317 have directly verified original payloads and eight have identical bytes corroborated by a separate Memento and the exact CDX record. Sixty-three indexed responses could not be verified. Gaps suspend clearance. [All attempts](provenance/acquisition.json) · [Parsed weekly populations](provenance/snapshot-audit.json)

Across the scheduled 02:00–05:00 New York windows, **3,288,454 seconds were clear**, **60,030 were blacked out**, and **2,289,116 were unknown** out of 5,637,600 pair-seconds. Of the 522 sessions, 308 had no unknown seconds, eight had partial coverage, and 206 were entirely unknown. The table retains missing quotes and schedule gaps. A session may contain both clear and blackout time. The one-second boundary counts reflect the inclusive release window.

| Pair | Split | Scheduled | Quote-complete | Fully unknown | Partial | Any clear | Any blackout | Clear sec | Blackout sec | Unknown sec |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AUDUSD | development | 194 | 191 | 75 | 2 | 119 | 3 | 1,271,037 | 3 | 824,160 |
| AUDUSD | holdout | 66 | 66 | 30 | 0 | 36 | 0 | 388,800 | 0 | 324,000 |
| AUDUSD | reference | 1 | 1 | 0 | 0 | 1 | 0 | 10,800 | 0 | 0 |
| GBPUSD | development | 194 | 191 | 74 | 3 | 119 | 20 | 1,229,622 | 43,219 | 822,359 |
| GBPUSD | holdout | 66 | 63 | 27 | 3 | 36 | 8 | 379,196 | 15,007 | 318,597 |
| GBPUSD | reference | 1 | 1 | 0 | 0 | 1 | 1 | 8,999 | 1,801 | 0 |

## Orders and performance

Both workflows replay the same native, hash-pinned MetaQuotes-Demo bid/ask quotes. Net R includes modeled executable spread. The protocol assumes zero additional commission/slippage, 1 ms activation latency and timestamp-based availability. Actual broker fills and queue priority were unavailable. Drawdown follows the combined pairs’ exit order, starting at zero. A dash denotes undefined performance for zero closes or an undefined profit factor with zero gross losses. June 12 is a separate reference day. August 31 begins a holdout already examined in v1.

| Workflow | Split | Pair-sessions | Candidates | Orders | Fills / closes | Net R | Mean R | Profit factor | Max DD (R) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | development | 388 | 1371 | 77 | 64 / 64 | -5.15134 | -0.08049 | 0.83981 | 11.85156 |
| baseline | holdout | 132 | 504 | 32 | 28 / 28 | -1.03474 | -0.03695 | 0.92607 | 5.46233 |
| baseline | reference | 2 | 18 | 1 | 1 / 1 | 0.20648 | 0.20648 | — | 0.00000 |
| strict | development | 388 | 1372 | 0 | 0 / 0 | — | — | — | — |
| strict | holdout | 132 | 505 | 0 | 0 / 0 | — | — | — | — |
| strict | reference | 2 | 18 | 0 | 0 / 0 | — | — | — | — |

The approved strict scan cleared 725 development, 216 held-out and 16 reference candidates. The spread gate passed 907 of the 957 calendar-cleared opportunities. Bias passed 336 of 907. Sweep passed 81 of 336 and reaction passed 22 of 81. Those 22 arms ended in 16 extreme breaches, four below-median volume rejections, one displacement failure and one insufficient reward. No strict fill exists from which to estimate return, mean, profit factor, drawdown or pending-order execution fidelity. The pending-order blackout regression uses an explicitly labelled fixture. [Gate counts and first blockers](approved/workflow-splits.json) · [Pair/direction metrics](approved/metrics.json)

| Download | Calendar-backed run | Absent-calendar control |
|---|---|---|
| All session windows and provenance | [Sessions](approved/sessions.jsonl) | [Sessions](control/sessions.jsonl) |
| Candles, pattern ledger, gates, plans and replay links | [Candidates](approved/candidates.jsonl) | [Candidates](control/candidates.jsonl) |
| Stable order IDs and levels | [Orders](approved/orders.jsonl) | [Orders](control/orders.jsonl) |
| Executable quote sides, rows and milliseconds | [Fills](approved/fills.jsonl) · [exits](approved/exits.jsonl) | [Fills](control/fills.jsonl) · [exits](control/exits.jsonl) |

## June 12 reference

[Three marked original charts with frozen replay evidence and decision links](june-12-originals/README.md)

GBP GDP was scheduled for 06:00 UTC. GBP/USD remained inside blackout through 06:30:00 inclusive. Two of four strict GBP short arms stopped on news, one on bias and one on the sweep. The three AUD short arms stopped twice on sweep and once on bias. Four of five AUD long arms stopped on sweep and one lacked the 15-minute reaction. The baseline reproduced the original reference outcomes. It filled a distinct GBP **long** and closed it on time for +0.20648R. The three supplied directions have no matching modeled fills. [Blind reference prediction](review/june12-lock.md) · [Original drawings and comparisons](../README.md#june-12-reference-marks)

The independent v1 review identified a development-only time exit 5.092 seconds after session close in AUD/USD case `766437cb803737321849`. Its published return is −0.41333R. Under a strict five-second exit deadline the outcome is unresolved. This discrepancy is retained in the baseline and the previously examined held-out return is unaffected. [Original finding](../review/verdict.md)
