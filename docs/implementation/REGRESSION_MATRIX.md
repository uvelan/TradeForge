# Regression matrix

| Scenario | Baseline | Fixed |
|---|---|---|
| TF-V31 evidence and protection | Missed observations and delayed receipts complicate decision attribution. | Verify pinned replay, stale writer refusal, protective reduction, recovery, late settlement and read-only presentation with [offline fixtures](TF-V31-ACCEPTANCE.md). |
| DEMO trendline press, drag, release at 1366×768 and 1920×1080 | Preview absent; zero saved items. | One saved trendline each; tests inspect draft and saved canvas pixels. |
| Click-click rectangle | Existing placement path | Valid two-click rectangle after outside release and Escape; actual rendered pixels. |
| Touch horizontal | No baseline touch assertion | Touch placement, click stroke selection, touch anchor edit, then persisted price after reload. |
| Risk/reward with left comparison scale | No baseline placement assertion | Left axis rejected, wheel zoom while armed, ordered entry/stop/target submitted and saved. |
| Empty time and second chart | No baseline adversarial assertion | Both rejected, then primary plot commits exactly one item. |
| Optimistic conflict | Existing backend revision guard | Browser sees real HTTP 409, reloads, and retains competing scene. |
| StrictMode, linked charts, replay, saved snapshot and SMT workflows | Six existing Chromium tests pass | Six existing tests pass; application already renders under StrictMode. |
| Python and frontend | 77 pytest, 4 Vitest, build passed | Same counts and production build passed. No schema or preference changes. |

PR #1 follow-up verifies every golden tool anchor after reload, long and short risk/reward, refresh and chart-scope cleanup, and fullscreen/resize coordinate projection. [Review regression evidence](TF-D01-REVIEW-FOLLOWUP.md)

The final review adds seven cases for mode exclusivity, single-anchor drag outcomes and invalid input. [Final regression evidence](TF-D01-FINAL-REVIEW.md)

## 2026-11-24: subsequent drawing and integration evidence

- TF-D02 added direct move/resize checks for the four golden tools, plus revision, Undo/Redo, reload, viewport and gesture-cancellation coverage. The [merged PR #2](https://github.com/uvelan/TradeForge/pull/2) and its [review report](TF-D02-REVIEW.md) record 77 backend, 8 frontend and 35 Chromium tests. These are historical results, not a new run.
- For the draft master-plan integration, see the [status ledger](STATUS_LEDGER.md#2026-11-24-superseding-status) for exact-head CI links and the [feature matrix](plan-integration-evidence/FEATURE-MATRIX.md) for limits. The two TF-I01 backend suites are linked in the [backlog](plan-integration-evidence/BACKLOG.json); they do not establish independent indicator oracle parity or full chart lifecycle acceptance.
