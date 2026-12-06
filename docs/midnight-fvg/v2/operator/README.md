# Reopen a saved chart decision

The September 22 AUDUSD case makes the chart defect visible without interpreting a small price difference. The mechanical limit filled. The lower operator limit rested until 05:00 New York. Both replays use the same raw bid/ask feed, case ID and cutoff.

| Actual journal and chart | Reviewed head (124196d) | Corrected operator view | Mechanical comparison |
|---|---|---|---|
| AUDUSD, September 22, `4f242f7001569256d0fa` | [Mechanical fill painted onto operator journal](browser-before/4f242f7001569256d0fa-M3-final.png) | [Operator order expired with no fill marker](browser-after/4f242f7001569256d0fa-M3-final.png) | [Mechanical fill at 0.71124](browser-after/4f242f7001569256d0fa-M3-comparison.png) |
| GBPUSD, June 3, `4697798064b568e4d124` | [Mechanical entry and fill](browser-before/4697798064b568e4d124-M3-final.png) | [Operator fill at 1.34540, target 1.34580, +0.615R](browser-after/4697798064b568e4d124-M3-final.png) | [Mechanical fill at 1.34532, time exit 1.34424, −0.643R](browser-after/4697798064b568e4d124-M3-comparison.png) |

The Playwright driver placed all three prices by clicking the candlestick chart, submitted, opened Learning Journal and reloaded. A new browser and API process reopened each journal link using the same database. At the original decision candle, it asserted the live chart series’ price lines, their labels and the drawing primitive’s markers. It rewound before the decision, advanced to the session close, and repeated the checks on M3 and M15. At an unfinished interval or the session boundary, the marker sits on the preceding completed candle. The event list identifies that placement and preserves the quote’s millisecond time. The filled control also checks the first cutoff immediately after its ask fill. Each run saved two decisions and two journal entries. Reloading, switching views, rewinding and advancing added zero rows to those tables and the paper-events table. [Before write counts](browser-before/review-writes.json) · [After write counts](browser-after/review-writes.json)

| Case | Original decision (UTC epoch seconds) | Manual entry / stop / target | Evidence at session close |
|---|---:|---|---|
| AUDUSD | 1790067240 | 0.71080 / 0.71050 / 0.71160 | Mechanical ask fill at 1790067358838 ms. Operator expired at 1790067600000 ms. [Before readback](browser-before/4f242f7001569256d0fa.json) · [After readback](browser-after/4f242f7001569256d0fa.json) · [Reopened decision](browser-after/4f242f7001569256d0fa-decision.png) |
| GBPUSD | 1780472340 | 1.34540 / 1.34475 / 1.34580 | Manual ask fill at 1780472411727 ms. Bid reached target at 1780472600394 ms. Mechanical ask fill at 1780474057673 ms. [Before readback](browser-before/4697798064b568e4d124.json) · [After readback](browser-after/4697798064b568e4d124.json) · [Reopened decision](browser-after/4697798064b568e4d124-decision.png) |

## Shared operator occupancy

The June 3 GBPUSD baseline decisions are `4697798064b568e4d124` at 1780472340 and `03af6cf2ba0ebe52881d` at 1780476120. The second limit is always 1.34450 / 1.34540 / 1.34435. For the resting reproduction, its activation at 1780476120001 ms precedes the first order’s ask fill at 1780476228377 ms and bid target at 1780476367974 ms. The original GET returned two target exits. The shared batch built from those same saved plans returned one target and one `PAIR_BUSY`. The repaired GET reproduces every batch event, including each quote row. [Before HTTP and batch](http-before.json) · [After HTTP and batch](http-after.json)

| First instruction | First at later activation | First final state | Second final state |
|---|---|---|---|
| Long 1.34408 / 1.34350 / 1.34442 | Resting | TARGET +0.586207R | PAIR_BUSY |
| Long 1.34414 / 1.34350 / 1.34540 | Open | TIME_EXIT +0.15625R | PAIR_BUSY |
| Long 1.34540 / 1.34450 / 1.34580 | Closed | TARGET +0.444444R | TARGET +0.166667R |
| Pass | No order | Pass | TARGET +0.166667R |
| Concurrent initial submissions and retries of the resting case | Resting | TARGET +0.586207R | PAIR_BUSY |
| Lower long at 1.34403 / 1.34350 / 1.34442 | Resting | SESSION_END, no fill | PAIR_BUSY |
| AUDUSD long, `8d8cea1b4e2e31f900a5`, at 1780470900 | Resting on AUDUSD | Observed resting at GBPUSD activation | GBPUSD TARGET +0.166667R |

Each isolated scenario issued real POSTs and GETs. With only the later decision saved it reached its target despite a mechanically occupied slot. Saving the earlier instruction recomputed chronology. Blocked instructions retain their original journal receipt and displayed plan, and the sole operator event records `unfilled / PAIR_BUSY`. Concurrent submissions yielded one receipt per case. The reverse-order, concurrent, pass and lower-resting scenarios also compared the final and rewound frames after a backend restart and counted zero read-side writes. [Assertions and driver](../../../../scripts/verify_midnight_operator.py)

## Reproduce

Use the pinned [original quote manifest](../../manifest.json) and corresponding quote directory. Run from the repository root with the Python and frontend dependencies installed, including Playwright Chromium. Each driver uses temporary storage and starts its own local services. The browser harness measures the real canvas series through the test Vite plugin. All journal actions use the public interface. The prices and replay cutoff travel through the normal product code.

```powershell
python -m pytest -q research_backend/tests/test_midnight_operator_timeline.py
python scripts/verify_midnight_operator.py --repo . --data $env:TRADEFORGE_MIDNIGHT_QUOTES --mode after --out evidence/http-after.json
python scripts/verify_midnight_manual.py --repo . --data $env:TRADEFORGE_MIDNIGHT_QUOTES --mode after --out evidence/browser-after
```

For the before run, use the same delivery drivers and specify `--repo <checkout-of-124196d>`, `--mode before`, and a separate output path. Install frontend dependencies in that checkout as well. Use the original run with no calendar pin for both manual and concurrency regressions. Epoch milliseconds follow the feed’s modeled quote availability. New York times use `America/New_York`.
