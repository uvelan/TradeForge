# PR #74 paper research findings

**15 December 2026 · FAIL for the complete release scope.** All five hosted runs passed for the reviewed commit. Sections 5–7 of the register identify outstanding implementation and acceptance gaps. Keep [PR #74](https://github.com/uvelan/TradeForge/pull/74) in draft. Real-money execution remains disabled. No real or practice orders were sent.

This report records the implementation at the SHA below. Checks for subsequent commits are tracked separately on the pull request.

| Reference | SHA |
| --- | --- |
| main | `3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf` |
| Inherited [PR #73](https://github.com/uvelan/TradeForge/pull/73) | `873ff9a9099007dc6098be8709e47349172678d8` |
| India start | `f5d034c1b48c60577461243c08efff5633abf181` |
| Reviewed India commit | `499e5345a0dfbbd7601cd3310546fc8f1b5ecb8b` |
| Reviewed GitHub test merge | `1ec60e0cbb0e350757af43b97a2d13b4395c2fd1` |
| Shared Git tree | `bf99ff98c1ed37951b5701a8557a520acdd76f4f` |

## Failure history

The original release regressions returned 14 failures and 3 passes. A fixture initially used the wrong profile binding. Correcting the binding exercised the intended expired-ticket rejection. Review later found a skipped stop at the first post-break open and late receipt contamination of a closed minute. Both failed deterministic tests before correction. A local review edit caused an indentation error, and an opening scanner query had an extra SQL argument. Both were repaired and retested. The [expanded Windows journey](https://github.com/uvelan/TradeForge/actions/runs/49512471374/job/152430493095) could not locate the exact saved rule label. Isolated Chromium returned zero matches for the nested markup and one with an explicit accessible label. The final Windows run passed the unchanged selector and timeout. [Older combined Windows run](https://github.com/uvelan/TradeForge/actions/runs/49452521491) logs identify the recorder and backend failures but do not establish their cause.

## Candidate checks

All five candidate runs used attempt 1. The controlled fixtures in hosted CI are separate from private parity. [Consolidated operating instructions](https://github.com/uvelan/TradeForge/blob/499e5345a0dfbbd7601cd3310546fc8f1b5ecb8b/docs/INDIA_RELEASE.md) cover input requirements, schema and rollback.

- Local Windows focused regressions passed 100 cases plus the two selected Forex cases. Three backup and restore cases passed separately. TypeScript, production build and full diff whitespace checks passed.
- [Hosted market load](https://github.com/uvelan/TradeForge/actions/runs/49513105613) passed 18 dense-recording tests, one forward soak and 54 release cases. Process restart preserved both evidence hashes across 39,692 ticks and 42 checks per side.
- [Connected build](https://github.com/uvelan/TradeForge/actions/runs/49513105592) passed. The artifact lists 60 sessions, NSE RSS unavailable and missing Dukascopy EURUSD and GBPUSD at 13:00 UTC on 13 November 2025. The [Windows preview receipt](https://github.com/uvelan/TradeForge/actions/runs/49513105585/job/152432780198) lists 62 sessions and both original hours with 60 bars each, 3,171 EURUSD and 4,563 GBPUSD ticks. Both runs report NSE RSS missing. The separate receipts show upstream availability varied by worker.
- [Windows 2025](https://github.com/uvelan/TradeForge/actions/runs/49513105585) passed 12 jobs including all six backend shards. The 2,089 expected identities ran exactly once, with 2,086 passes and the two private T10 cases and POSIX FIFO case skipped. The public journey passed saved rule replay, linked panes, six widths and restart. Three Chromium shards covered 91 + 81 + 81 unique tests. Recorder 26, specialist replay 62, frontend unit 59.
- Separate local checks of the pinned RELIANCE session on 1 February 2021 matched 3,499 non-empty chart values for EMA, ATR, RSI, MACD, VWAP and anchored VWAP across seven intervals. Simultaneous publication, selection, reopened dispute and a restore followed by two startups preserved the halt and dispute evidence.
- [Linux push](https://github.com/uvelan/TradeForge/actions/runs/49513105606) and [Linux PR test merge](https://github.com/uvelan/TradeForge/actions/runs/49513120421) each passed all six jobs. Both had 2,087 backend passes and two expected private T10 skips. The 2,089 backend identities matched the Windows collection. Both Linux runs had 128 + 125 default browser cases, 26 recorder cases and 62 specialist replay cases. The default browser identities matched clean Playwright listing on both platforms with no duplicates or omissions. Midnight fixtures, build, restart, launcher and restore checks passed.
- All five hosted runs passed on attempt 1. Test merge `1ec60e0cbb0e350757af43b97a2d13b4395c2fd1` has the same tree as the head. No shared history was rewritten.

## Requirement and evidence register

The code delta from the India starting point spans 44 files. The reviewed diff against main spans 170 files, including #73. A test verdict below applies to the named behavior only. A missing input is reported separately from missing work.

| Requirement | Implemented and observed | Remaining acceptance or implementation |
| --- | --- | --- |
| 1 · provenance | An isolated worktree started at the full remote India head, 14 commits beyond #73 and 28 beyond main. Both ancestor checks passed. | The existing checkout and its uncommitted changes were preserved. |
| 2 · trading boundary | Cash order preparation, submission and handoffs remain hard-disabled. Read-only exposure and reconciliation remain available. HTTP tests exercised every cash action, expired ticket retries and a provider client that fails on outbound access. Paper instructions use the local ledger only. | Optional OANDA practice remains a separate, explicit opt-in feature. No real or demo order was sent. No credentialed integration was exercised. |
| 3 · F1 | Before, a two-second quote consumed at 90 seconds filled an entry expiring at 60 seconds. After, no fill or fee, with expiry minus 1 ms admitted and equality or later rejected. Worker transactions serialize cursor and book. Frozen batch and evaluation records reproduce decisions without current time. | No migration invents clocks for old accounts. |
| 3 · F2 | Before, reset accepted an UNPRICED position. After, 409 with account reason, persistent lock, reviewed continuation on a recording, later quote exit and one linked journal record. Malformed and inconsistent ledgers remain locked. | Operational reconciliation requires a genuine fresh observation. |
| 3 · F3 | Before, the first five rows from 09:17 qualified. After, first complete M5 opens at 09:20 and ends at 09:25 IST. All seven intervals tested. Later review fixed the skipped reopening stop and minute-late receipt. | Full scanner, historical, chart and live parity across every indicator remains unproven. |
| 3 · F4 | Before, a complete disputed revision passed explicit-ID loading. After, cash conflicts block normal use and export. Both sources remain available for comparison, with reviewer selection, immutable history and upgrade/reopening cases. | Historical instrument identity is only as strong as supplier evidence. No automatic reconciliation across changed ISINs. |
| 3 · F5 | Before, the company and peer were displaced by later news. After, issuer and peer metrics survive 19,999, 20,000, 20,001 and 25,000 newer records. Hosted logs show the covering index for the single-issuer lookup. | This is not a full-market capacity benchmark. |
| 3 · F6 | Before, 25 December 2026 triggered a regular job. After, no premarket run. A Saturday notice moves the window relative to opening. Claims are serialized, bounded and persistent. | Calendar coverage needs updated notices for revised dates and explicit authority outside covered years and venues. |
| 4 · prior cases | Neutral Forex exit sequence, latest 500 eligible manual outcomes, replacement exposure of ₹59,940 under a ₹1,00,000 ceiling, and separation of publication and receipt clocks passed the targeted regressions. | No live order operation was needed. |
| 5.1 · acquisition | Durable FX day, cash page and issuer queue. Tests covered repeated enqueue, cancellation and resume. BSE daily reference was checked against the public 13 November 2025 file, including ISIN and a 1510.60 INR close. | No evidence for continuous free BSE intraday data, a full multi-year run or every source entitlement. |
| 5.2 · health | Existing recorder arrival order, gaps and reconnect history. Added size and freshness diagnostics. | No certified feed entitlement or market-day observation. |
| 5.3 · identity and actions | Optional dated membership filter, atomic disputes, retrospective split, bonus, cited dividend and rights treatment with raw prices preserved. | Delistings, renames, provider identities and adjustment history are not complete across the universe. |
| 5.4 · issuer evidence | Resumable issuer lists, optional dated membership checks, three annual ROIC values, dated peer count, ratio and optional ownership, maturity and pledge fields. | No verified automated coverage of every filing scope, maturity schedule or eligible NIFTY 500 issuer. |
| 5.5 · events | Strict pre-release estimate selection rejects revisions received at or after release. Fact metadata and five-minute reaction evidence retained. | Matched sector and benchmark reaction intervals, uncertainty, longitudinal flows and robust cross-source announcement deduplication remain incomplete. |
| 5.6 · macro | Existing public market history and calendar, cited macro inputs, sector breadth and benchmark context. | Complete verified VIX, crude, USD/INR and global session alignment remains unproven. |
| 5.7 · candidates | Reviewed prior sessions and optional opening refresh. Long, short, no-trade and stale suppression tests use closed observations, range, volume and spread costs. | No full market-day observation, liquidity certification or automatic order routing. |
| 6.1 · synchronized SMT | Shared recording, aligned close times, lagging peer gate, receipt cutoff, replay checkpoints. | Historical publication views are explicitly distinct from strict forward receipt evidence. |
| 6.2–6.3 · rule parity and builder | Cash capability table, bounded nested AND/OR, invalidation, multiple intervals and saved version evaluation in Replay. | Cash and Forex still have distinct editors and incomplete pattern parity. Full decision-by-decision explanatory parity is outstanding. |
| 6.4 · validation | Rolling holdout, stored grids and sensitivity, optional membership pin and circular block stress. | Formal multiple-comparison correction and portfolio correlation modelling remain incomplete. |
| 6.5 · paper accounting | Displayed capacity, no unchanged-size reuse, entry delay, queue and sector assumptions, partial exit obligations, long and short cash checks, explicit fees and unpriced risk. | Top of book cannot establish deeper queue priority. Complete marked portfolio correlation and dated tariff coverage are unverified. |
| 6.6 · demotion | Drift groups exclude disputed or legacy baselines. Acknowledgement is durable and tied to the evidence. | Comparable-sampling promotion and demotion are not established end to end. |
| 6.7–6.8 · journal and coach | Settlement replay, idempotent journal link, evidence-backed behavior flags, daily and weekly reports, five-label screenshot and cutoff checks and unverified model text separation. | Complete competency tracking and independent recomputation of every model or screenshot claim remain open. |
| 7 · operator experience | Linked chart timeframes, persisted replay position, manual paper chart actions, keyboard seek and six hosted screenshot widths. | Complete terminal consolidation, every touch/orientation and keyboard journey, exhaustive contrast and independent real-history numerical checks for every indicator are outstanding. |
| 8 · focused checks | 100 combined tests plus two selected Forex tests and three focused backup cases. Production TypeScript and Vite build and diff whitespace checks passed. | The restored public fixture cannot prove private archive parity. |
| 9 · Windows | SHA-bound detached preparation with Python 3.13 x64, Node 24, locked dependencies and Chromium. Public and private plans printed. Private-only runner returned BLOCKED for all three absent variables. | Private full cycle was not run. No approved private data was substituted or uploaded. |
| 10–11 · hosted evidence and decision | See [candidate checks](#candidate-checks) and [review disposition](#review-disposition). | Public CI cannot remove the remaining implementation or private evidence gaps. |

## Supplemental evidence

- A simultaneous Upstox and Kite fixture import blocked both originals. Selecting one revision permitted research and a new contradictory volume reopened the dispute. Backup, restore and two startups preserved the lock, resolution and original report warning. The strict 09:20 clock excluded a 09:15 publication received at 09:30.
- The [pinned public RELIANCE sample](https://raw.githubusercontent.com/gsidhu/nse-intraday-data/c95d7f187c2a317ca6a2287148cf10c50a80e928/2021/FEB/01FEB/01FEB/RELIANCE.txt) matched SHA-256 `5928d09d18af9bb6538c3fa204a60cb70eb9a8fec357fa072ecf19de76d6caa4`. Independent weighted sums and Wilder recurrences matched the chart calculations. Warm-up outputs were checked separately from the 3,499 numerical values. See [numeric receipt](indicator-validation.json) and [restore and concurrency receipt](supplemental.json).
- [Public BSE equity file](https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20251113_F_0000.csv) SHA-256 `35522dc41ee5061955b5519c78150f096ce96cf0d12897224f95e203283b2988`. Daily reference only.
- The public preview covers 500 stock identities, 2,087,930 observations and 46,507 events. Windows recorded EURUSD hash `2f47bcb14e0a2c4dcd6d65eb819b85f1b5168b656d1f5f67c3dcd2240569f014` and GBPUSD hash `e62601c5214462c312df73b2fbcf8586d249bfb2036cd42a6d3ce4a1169fce56`. Local HTTP checks timed out for both hours and NSE RSS. No alternative quotes were inserted.
- The [Windows public run](https://github.com/uvelan/TradeForge/actions/runs/49513105585) captured chart views at 320, 390, 768, 1024, 1366 and 1920 pixels. Screenshots were retained as CI artifacts.
- In the numeric receipt, frame keys are minutes. Price-based indicator values are in paise and RSI is dimensionless. Counts exclude warm-up values. The last display interval may be partial.

## Review disposition

**BLOCKED for private parity.** Windows preparation succeeded. The private runner returned exit 2 because the T10, paired snapshot and Midnight source variables were unset. No substitute data was used. The [Windows verification and recovery instructions](../../INDIA_RELEASE.md#windows-acceptance) require the verified head SHA for a new run.

**PENDING EXTERNAL VALIDATION.** Broker entitlements, installed-terminal certification and elapsed market-day studies remain unverified. These are separate from the public offline checks.

At review time GitHub reported no active branch rules and no unresolved inline threads for #73 or #74. The test merge had the expected parents and the same tree as the reviewed commit. The overlapping #73 draft remained intact. No approval, merge or auto-merge was performed.
