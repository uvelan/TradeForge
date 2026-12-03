# TradeForge — Master Implementation Plan v1.0

**Planning authority:** ChatGPT (architect, risk reviewer, acceptance owner)  
**Implementation authority:** Codex / selected implementation LLM (code, tests, commits, pushes, PRs)  
**Baseline examined:** `0dcc2156becf58e6f4f571435bf635dc8c7a58f2` (`main`, 2026-11-15). **Re-fetch HEAD before every iteration.**  
**Product:** single-user, Windows-local-first personal Forex terminal for Learn → Analyze → Plan → Replay → Paper → Broker Practice → Live (future) → Review.  
**Status:** planning artifact; none of the following backlog work is represented as completed by this document.

## 1. Non-negotiable mission and modes

TradeForge is **not** only a simulator. It must support a complete personal trading lifecycle while maintaining hard boundaries between distinct kinds of authority:

| Mode | Market data | Orders | Authority | Gate |
| --- | --- | --- | --- | --- |
| LEARN | Synthetic or verified examples, visibly identified | None | Education | Available offline |
| ANALYZE | MT5 read-only / archived verified feeds | None | Market research | Data-trust checks |
| REPLAY | Frozen, source-pinned past market state | Modelled only | Historical model | No future information |
| PAPER | Live or archived broker-like data; simulated fills | Simulated only | Paper ledger | Validated model, clear labels |
| BROKER_PRACTICE (future) | Connected broker demo/practice account | Real API orders in **non-live demo account** | Broker confirms fills | Integration and risk gates |
| LIVE (future) | Authenticated real broker account | Real monetary orders | Broker authoritative | Separate explicit activation and safety approval |

**Do not wire live order submissions in current phases.** Define versioned interfaces, risk invariants, and contract tests first. When a demo broker becomes available, verify actual broker specification, request/response, asynchronous fill, reconnect and reconciliation. Live trading later requires an explicit separate owner approval and independently tested kill-switch, caps and fail-closed behavior.

## 2. Verified TradeForge baseline and issues

Inspected: `frontend/src/{App,components,Drawings,indicators,features.test}.tsx`, `research_backend/app/{indicators,drawings}.py`, existing Playwright research specs, prior UI status docs and current GitHub tree. Static source inspection; **the user's reported runtime drawing failure has not been independently reproduced on their Windows browser**.

- `Drawings.tsx` exposes 17 tool labels and a primitive renderer. Its tool interaction is mainly sequential chart clicks; it lacks general on-chart shape hit-testing, selection handles, intuitive drag/resizing and full pointer-gesture state management. `components.tsx` uses a native click handler, exact timestamp lookup (`linkedBars.current.get(time)`), boundary and drag-distance checks, making coordinate misses a critical debugging path. The current Playwright test checks two-click trendline creation and persistence, not arbitrary drawing hit/drag/touch behavior.
- `useDrawingBook` asynchronously stores whole scene revisions. Test rapid edits, stale saves after scope changes, concurrent tab 409 conflicts, undo/redo on failed writes and React strict-mode mounts. Do not claim a specific root cause until reproduced.
- `indicators.py` registers SMA, EMA, WMA, Bollinger, Donchian, RSI, ATR, MACD, swings, ROC and NATR (11). `indicators.tsx` stores one selected conventional indicator and period. Users need multi-indicator instances, individual settings, visibility, ordering, pane placement and presets, plus missing conventional and ICT/SMC indicators.
- `App.tsx` has about 814 lines and orchestrates many chart and workflow effects. It is a refactor candidate; do not blindly split it without preserving state and cross-route behavior.
- Existing SMT works with independent pivots, confirmation and bounded UTC matching, but additional multi-range, session-aware and multi-instrument analyses should be separate **versioned** strategies rather than silent changes to current event semantics.
- Existing data/strategy architecture has unresolved canonical storage, tick coverage and broker ledger tasks in `docs/research/`. Keep them on the critical path of any paper/live feature.

## 3. External implementation references and adoption boundaries

Use source-level study and pinned upstream SHAs, not README claims or stars, before choosing an implementation. The implementer must compare API compatibility with pinned `lightweight-charts` v5.3.0 and current React/Vite versions.

| Reference | Concrete reusable design | Decision |
| --- | --- | --- |
| `deepentropy/lightweight-charts-drawing` | v5 `src/runtime/manager.ts`, `src/core/interact/{drag,placement}.ts`, hit-test geometry, pointer/touch tests, single-series primitive | **First candidate** to pilot as a drawing interaction engine behind adapter/feature flag; maintain TradeForge drawing IDs and persisted schemas |
| `ordercraft-hq/terminal` | `frontend/src/components/Modals/IndicatorsModal.tsx`, indicator registry, multi-pane controls, DrawingCanvas and drawing coordinate helpers | UI behavior reference; **do not** adopt Go backend or wholesale replace frontend |
| `dylanpersonguy/OpenCharts` | TradingView-like toolbar, chart preferences, paper trading interface | Interaction and practice workflow reference; chart uses older v4 APIs, so no direct v5 drop-in assumption |
| `rohanbeingsocial/candlekit-charts` | `docs/replay-system.md` immutable cursor/manifest, multi-series replay, cache/prefetch | Deterministic replay reference; evaluate only isolated component integration |
| `Gregorius-XV/GXV-SMT-Divergences` | SMT session/range filters, auto/manual peer selection, clutter management | SMT UX/methodology reference; port logic only after independent causal fixtures |
| `cantolab/forever-model` | FVG/SMT/OB conjunction and warnings about weak standalone signal frequency | Study model, avoid treating a confluence label as proven alpha |
| `joshyattridge/smart-money-concepts` | SWING, BOS/CHOCH, FVG, OB, liquidity definitions | Calculation oracle/reference only; retrospective labels require availability correction |
| `Ckola99/aletheia-hft` | Separation of signal engine, risk gate, broker adapter, event reconciliation, practice execution | Architecture reference for future broker execution; its Java/Spring stack is not a migration recommendation |
| `nautechsystems/nautilus_trader` | Virtual-time event engine, order/fill lifecycle and deterministic execution simulations | Optional isolated parity benchmark **after** data and risk contracts are correct |
| `freqtrade/freqtrade` | Lookahead-analysis and recursive-indicator tests | Independently implement causal tests; no crypto bot dependency |

GitHub URLs are `https://github.com/<owner>/<repo>`. Pin full SHAs in `docs/implementation/UPSTREAM_REFERENCE_LOCK.md` with inspected paths and comparison results. Personal local use does not automatically remove upstream license/notice or data-feed terms; retain applicable terms while prioritizing implementation utility.

## 4. Target architecture: keep the current stack

Keep **React 19 + TypeScript + Vite + Lightweight Charts 5 + FastAPI + Python + SQLite + Parquet/Polars**. A new framework must meet a demonstrated product or performance necessity with end-to-end migration/rollback analysis; cosmetic preference is not a justification.

### 4.1 Frontend contracts

- `market-context`: selected symbol, timeframe, price basis, feed, dataset manifest, replay/live information frontier; immutable context snapshot per request.
- `chart-surface`: owns chart lifecycle, series, coordinate system and pointer integration. Chart instances do not recreate on unrelated panel changes.
- `drawing-engine`: explicit finite-state machine `IDLE → ARMED → PLACING → SELECTED → DRAGGING/RESIZING → SAVING → IDLE`; normalized time/price anchors, geometry hit-tests, pointer capture, Escape and undo/redo; legacy scene adapter.
- `indicator-engine`: multiple independent indicator instances with stable IDs, versioned definitions and typed parameter schemas, panes and renderers, per-instance toggles, cache keyed by immutable input identity.
- `signal-engine/view`: SMT + structure events with `pivot_at`, `confirmed_at`, `available_at`, `invalidated_at`, source/evidence revisions; no hidden future observations.
- `workspace`: resizable panels and chart layouts, user preferences and shortcuts without confusing persistent research objects with browser-only state.
- `learning`: linked signal/plan/replay/lesson objects with stable IDs and explicit uncertainty.
- `execution-ui`: order ticket and broker readiness only via typed mode-aware gateway; never send orders from a chart primitive.

### 4.2 Backend contracts

- `MarketDataRepository`: authoritative immutable and versioned inputs (no UI-created verified bars).
- `IndicatorService`: pure causal, deterministic calculations on validated input; independent provider of first availability.
- `SignalRepository`: append-only transitions and correction/revision projections.
- `BacktestExecutionEngine`: modelled orders/fills with costs, unresolved cases and instrument specs.
- `PaperBroker`: simulated order lifecycle with immutable event log and account ledger; live broker adapters cannot be used here.
- `BrokerGateway` (future): provider-specific read/status/order APIs behind capability flags, with idempotent client order IDs and reconciliation.
- `RiskGate`: independently evaluates every proposed order at server boundary, rejects stale prices, disconnected feeds, invalid sizes, missing specs, limit breaches and unapproved mode.

Shared interfaces must not hardcode EURUSD pips, account currency, contract size or assumed broker support. Store instrument/account specification snapshot and conversion rate with first-availability timestamp.

## 5. Architecture and product acceptance invariants

1. A selected historical signal may be **drawn at its pivot** only at or after its `available_at`; never earlier.
2. Replay cutoffs use available data across **all panes**; H1 candles cannot authorize M5 action until the H1 close and provider arrival.
3. Corrections and ordinary invalidations preserve history but retract *active* alert status.
4. A price path with unknown quote coverage cannot produce trusted fill or expectancy.
5. UI marks must be scoped by instrument, source, timeframe, workspace where appropriate, and schema version. Persist time/price, not pixels.
6. No shape is declared working until mouse/drag/touch, zoom, chart switch and reload tests pass.
7. Each conventional indicator can be added more than once with independent parameters, removed/hidden, and applied without crashing other panes.
8. No simulated or paper P&L appears as broker-reconciled cash results.
9. All broker intents, submissions, acknowledgments, rejections, fills, cancels and corrections are separate auditable events; broker fills are authoritative for execution.
10. `LIVE` stays disabled without explicit credentials, verified broker capabilities, practice acceptance, safety gate and user activation.
11. Every iteration preserves an existing green baseline, forward/backward compatibility, and a tested rollback route.
12. No artifact is counted delivered unless pushed to remote and verified there. CI pass alone is insufficient for real interactive UX.

## 6. Implementation backlog — small reviewable increments

Each ID is a **separate PR** unless the reviewer explicitly groups contiguous tiny tasks. Complete them in this dependency order. No 12-feature single-commit releases.

### TF-000 — Baseline, backups and reproducible repro (must be first)

- Fetch HEAD, lock dependencies, record health of Python tests, `tsc`, Vite, Vitest, Playwright and Windows CI.
- Create fixtures and collect console, network, video and screenshot for user-reported drawing failures and UI shifts at 1920×1080 and 1366×768 on Windows; ensure one DEMO fixture works offline.
- Capture source SHA, SQLite schema version, archive manifest hashes, browser local workspace/preferences export. Back up DB + Parquet roots consistently to an isolated location; rehearse restore without overwriting source data.
- Deliver a reproducible issue matrix (repro steps, expected/actual, source candidates). **Do not claim failure reproduced if it wasn't.**
- Gate: pre-change behavioral test suite and verified backup/restore; no baseline changes except instrumentation/tests/docs.

### TF-D01 — Make drawing placement reliable (P0)

- Reproduce failed placement; inspect chart input capture and coordinate transforms, left/right price scale offsets, pane bounds, time coordinate matching and click vs pointerup behavior, scrolling/fullscreen and chart overlay.
- Evaluate `deepentropy/lightweight-charts-drawing` v5 manager vs a small adapter. Choose via tested pointer interactions, not by declared tool count.
- Implement/pilot one chart-surface interaction FSM with visible placement preview and cancellation; first tools: horizontal, trendline, rectangle, long/short risk/reward (or an equivalent small golden subset).
- Preserve existing `chart_drawing_versions` and legacy horizontal levels via **non-destructive adapters**, stable IDs, revision and source scope.
- Tests: click-click, drag, zoom/pan, missing candle/time coordinates, outside plot, left axis overlay, mouse/touch, StrictMode remount, 2+ charts, reload, 409 conflict. Gate: all golden shapes actually visible and editable in real Chromium against offline dataset.

### TF-D02 — Complete drawing lifecycle (P0)

- Build on-chart hit testing, selection handles, move/resize, multi-select if library supplies safe behavior, tooltips, context toolbar, lock/hide, keyboard undo/redo and snap-to-OHLC. Clearly distinguish manual FVG/SMT marks from detected signals.
- Single undo/redo coordinator with asynchronous persistence and stale-write protection. Prevent loss during symbol/timeframe changes and rapid edits. Show conflict resolution, not silent overwrites.
- Only then expose extended tools (Fib, channels, arrows, text and measurements) that individually pass tests. Treat catalog > functionality count as failure.
- Gate: reproduce common TradingView-like gestures, hover target hit, persisted edit after reload and undo/redo after errors. A user should never need to select drawing IDs in a dropdown to move a chart line.

### TF-U01 — UI stability and navigational consistency (P0)

- Break `App.tsx` responsibilities by feature boundaries **incrementally**, behind stable routes. Use a single chart lifecycle owner; isolate socket/polling/replay/drawing effects and prevent state leaks across source changes.
- Ensure the source/timeframe switch cancels stale requests; pending save cannot overwrite new context. Remove event listeners/timers on unmount; avoid chart recreation on cosmetic changes.
- Make watchlist, toolbar, Evidence Inspector and tools resizable/collapsible; persist panel arrangement. Stabilize responsive chart height, disabled controls, loading/error/empty states and focus management.
- Gates: 100 navigation cycles, chart mount/unmount, rapid source changes, React StrictMode, 1/2/4 chart interactions, no console exceptions, no leaked timers/listeners, screenshot diff within accepted tolerance.

### TF-I01 — Multi-indicator UX and math parity (P0/P1)

- Replace one-selected-indicator state with an **instance registry**: per-pane multiple overlays/oscillators, indicator instance ID, parameters, style, visibility, and a shared searchable dialog with favorites, categories, add/remove/hide/settings.
- First preserve and validate all existing 11 definitions. Add common missing indicators as documented: ADX/DMI, Stochastic, StochRSI, CCI, Keltner, SuperTrend, VWAP **only if meaningful volume basis exists** (FX tick volume is not centralized real traded volume), and optionally HMA.
- Use TA-Lib as isolated independent numeric oracle, not blindly as production runtime. Pin seeding/warmup, buffer policies and no-bar indicators.
- Gates: add RSI + MACD + two EMAs simultaneously; independent settings; pane scale correctness; persists across refresh; exact prefix tests and reference numerics on valid contiguous data; no false unsupported volume confirmation.

### TF-S01 — Advanced SMT, but preserve current SMT semantics (P1)

- Keep existing causal SMT `v2` events stable. Add optional, separately versioned modules for multi-range SMT (15m/30m/1h/90m/4h etc.), multi-symbol peers, correlation direction/inverse handling, session filtered SMT, sweep-qualified SMT, overlapping event de-cluttering and candidate explanation.
- Study GXV SMT, Forever Model, CantoLab disclaimers and existing TradeForge timestamp evidence; do not silently transplant Pine repainting or retrospective HTF values.
- Define UTC pivot matching tolerance, independent swing confirmation, non-reuse/monotonic pairing, exact leader, provenance, status transitions, multiple comparisons and *signal_available_at*. Separate visual pivot from actionable confirmation.
- Provide an interactive SMT debugger: matched pivot lines on each pair, offset in bars, price differences in pips, pivot-ready, matching-window close, confirmation, invalidation, feed comparison and stored evidence.
- Gates: EURUSD/GBPUSD 0, ±1, ±2 bar offsets; M5 01:50 pivot/02:25 IST availability fixture; HTF after LTF cutoff; missing bars, session DST, corrections and late arrivals. Signals may inform plans but never auto-authorize a trade.

### TF-I02 — Causal ICT/SMC/CRT framework (P1)

- Independent, versioned event providers for swings/structure HH HL LH LL, BOS, CHOCH, MSS with displacement, liquidity highs/lows, sweeps, FVG/IFVG (open/partial/fill state), OB only after firm rules, HTF context, CRT reference/sweep/reclaim and session levels.
- Validate definitions against pinned `smart-money-concepts`, Pine references and current math with golden frames; preserve `anchor_at`, `confirmed_at`, `available_at`, `invalidated_at`, `rule_version` and `source_revision`.
- Each indicator configurable and stackable; real-time previews visually separate from completed signals; alerts only from verified data.
- Gate: prefix/suffix differential tests and replay; candle correction revision; deterministic screenshot of overlays; explain every entry condition and invalidate correctly.

### TF-L01 — Personalized Learning Coach and process tracker (P1)

- Implement learning syllabus from zero to confident independent trading: market data, sessions, structure, liquidity, SMT/CRT, risk, execution, psychology, review. Prioritize listening/interactive explanation optionally but remain usable offline without AI API.
- Introduce checkable skill objectives, short quizzes, blind replay drills, hypothesis before reveal, mistakes tagged to specific candles/signals, spaced review, journal links, skill proficiency evidence.
- Per-setup workflow: `Context → Observation → Evidence → Hypothesis → Setup → Trigger → Invalidation → Risk → Execution → Management → Review`.
- Separate `LEARN` from `ANALYZE` and `PAPER` by data source and labels. Training examples must not masquerade as live signals.
- Gate: learner completes a blind SMT lesson, gets incorrect interpretation challenged, sees a saved linked chart/journal lesson and can resume after restart.

### TF-P01 — Paper execution and ledger (P1)

- Make paper mode real application behavior (not one-off sample breakout stats): typed order intent, accepted/rejected, pending/open/partial fill, modified/canceled/expired, filled, stop/target, fee/swap, position and account event ledger.
- Use broker-style instrument specs, bid/ask, spread, time in force, supported order types and deterministic simulation rules. Correct partial fills only if specified model supports them; otherwise mark unsupported. No fake executable size.
- Support manual paper entries, exits, stop/target modification and practice risk caps. Maintain replay and live-data paper accounts separately.
- Store stable trade/position identity including scale-in/out, netting/hedging modeling, fees, and realized/unrealized P&L. Results are **PAPER**, never broker-reconciled.
- Gates: disconnect, duplicate user submit, stop/target overlap and quote gap, cancellation racing with fill, size/precision errors, P&L accounting invariants, restart idempotency, negative/oversized positions rejected.

### TF-E01 — Broker capability contracts (P1, no live order wiring)

- Introduce broker-neutral `BrokerCapabilities`, `InstrumentSpecification`, `OrderIntent`, `PreTradeRiskDecision`, `BrokerOrderAck`, `Fill`, `OrderStatus`, `AccountSnapshot`, `BrokerEvent`, with stable IDs and schema versions.
- Implement a read-only adapter stub and fully deterministic fake broker for CI; define future MT5 `MetaTrader5` adapter isolation (Windows process terminal, account/session status) and optional OANDA/other brokers only after chosen by user.
- Risk gate is independent of UI. Must verify account mode/currency/contract specs, freshness, market hours, spread/price deviation, max exposure and daily loss caps, active orders, disconnect and emergency disable.
- Gate: adapter contract tests, no live credential dependency; no code path capable of sending live orders without an explicitly provisioned adapter and capability.

### TF-E02 — Broker practice integration (future; blocked pending broker demo access)

- Once a broker demo/practice account is available, connect *only* the practice account. Start read-only account/spec/history then limited demo orders under explicit enablement.
- Test order accepted/rejected/pending, order expiration, partial fills, stop/target, reconnect, stale/out-of-order notifications, idempotent retries, kill switch, external manual broker actions and reconciliation against broker execution history.
- Never infer successful execution from HTTP/SDK success alone; the broker must confirm. Fail closed on unknown order state and reconcile before resubmission.
- Gate: complete recorded practice-account acceptance pack and negative tests, user review, signed plan for live feature.

### TF-E03 — Live broker execution (future; separate explicit approval)

- Do not initiate this phase until TF-E02 is independently reviewed and a live account exists. Require separate kill switch, disabled-by-default feature flag, per-order human confirmation (unless separately authorized), risk budgets and broker-state reconciliation; encrypted credentials and safe operational recovery.
- Correctness requires live-specific account balances, live spreads/margins, network outages, no orphan orders, duplicate prevention and broker-statement reconciliation; no claim of execution-grade safety from sandbox tests alone.
- Gate: owner authorizes scope + validated practice test evidence + explicit operational controls. Do not enable by merely changing one environment variable.

### TF-R01 — Reliability, storage and performance (parallel after U01, mandatory before high-volume/real phases)

- Complete prior research T01–T08 dependencies: authoritative bid/candle reconciliation, corrupt duplicate detection, crash recovery, canonical manifest, streaming quote partitions, correct fill assumptions and plan/ledger identity.
- Bound data scans, cache memory, large chart history, page sizes and indicator workers; measure replay 1 day/1 month and 1M+ quotes, 4 charts × 5,000 bars, hundreds of drawings, multi-session soak, Windows backup restore.
- Benchmark newest implementation against TF-000 baseline; no automatic repository upgrade to Go/Rust/.NET without measured and testable advantage.
- Gate: stable inputs produce identical event hashes on repeat, no unexplained P&L drift, bounded resource usage and an executable rollback drill.

## 7. Complete personalized product flow

1. User opens saved workspace (e.g., London SMT / EURUSD M5 vs GBPUSD M5).
2. Learn mode shows objective and a blind chart challenge; no future leakage.
3. Analyze mode applies multiple technical and structural indicators, captures data trust and context.
4. SMT or CRT event opens the Evidence Inspector; user evaluates HTF, sessions, volume **only where source-appropriate**, structure and macro calendar risk.
5. Plan builder captures hypothesis/trigger/invalidation; only legitimate verified account specs produce authoritative size; allows **NO TRADE**.
6. Risk gate checks prospective trade, then routes to replay / paper order ticket / broker practice in the authorized mode.
7. Execution events (paper or broker) are reconciled; lifecycle and fees stored independently from analysis.
8. Review shows planned vs actual, MAE/MFE where trustworthy, mistakes, confidence and counterfactual; append to journal and spaced learning.
9. User can resume same workspace and record versions across restarts and code migrations.

## 8. UI design requirements

- TradingView-like functional gestures, not a visual clone; central chart remains dominant.
- Left tool rail for drawings, optional watchlist; search-and-add indicators with favorites; right Evidence/Trade/Coach inspector; bottom replay/order/positions/journal tabs; saved layouts.
- Session times use historical IANA zones, display IST optionally, store UTC. Clearly label `LIVE`, `PAPER`, `REPLAY`, `SYNTHETIC`, `UNVERIFIED` without ambiguous colors.
- User-selected indicator/signal families per workspace; all toolbars have working actions and tooltips.
- Preserve keyboard focus, Escape, undo/redo, chart hover and context menu behavior. Pointer interactions must work with mouse and touch.
- A measurement/position drawing must show precise entry/stop/target/distance/R; show P&L only with verified instrument/account specs.

## 9. Git protocol — guarantee no unreviewed overwrites

**Per iteration:**

1. `git fetch origin`; verify remote default branch SHA. Confirm clean working tree or account for user changes; never `reset --hard` or delete untracked work without explicit approval.
2. Start `feat/TF-<ID>-<short-scope>` from latest reviewed `origin/main`. Commit baseline documentation and tests as appropriate; do not edit unrelated tickets.
3. Before data/schema changes: create verified, restorable off-repo backup of SQLite+WAL/SHM and Parquet/catalog roots. Never commit market data, broker credentials, generated secrets, or backup files.
4. Develop in small commits (`test: reproduce`, `fix/feat`, `docs`), conventional messages and ticket IDs. Every commit must have a coherent build/test state when possible.
5. Run required checks **locally** (backend, frontend build, Vitest, Playwright isolated dataset, formatting/type checks and data migration smoke), attach evidence/screenshots/trace. Fix failures; no 'expected' red CI without precise waived gate.
6. Update append-only `docs/implementation/STATUS_LEDGER.md`, `DECISIONS.md`, `REGRESSION_MATRIX.md` and feature inventory. Mark `shipped` only when real tests pass; add superseding entries rather than silently rewriting history.
7. Push branch using configured GitHub access. Verify `git ls-remote origin refs/heads/<branch>` matches actual `git rev-parse HEAD`, and that GitHub can display commit/diff. Open PR against `main`. Confirm GitHub Actions completes and status; do not infer CI success from queued or in-progress.
8. Submit handoff below. **Stop** after branch and PR are ready for ChatGPT review. Do not merge, push directly to main, begin another task, or claim approval.
9. ChatGPT reviews pushed SHA, exact diff, tests and demo; verdict `APPROVE`, `CHANGES REQUIRED` or `BLOCKED`. Only approved work is merged by the authorized user/implementer and verified on remote `main`.
10. After merge, annotate exact merge SHA and ledger checkpoint; new work branches from current main. Roll back using feature flag or revert of the isolated merge; never destroy saved user data.

**If push is impossible:** report exact authentication/remote failure and local SHA; no claim of delivery. Do not request credentials in chat or log them.

### Required implementer handoff

```
Task ID:
Base main SHA:
Working branch:
Local HEAD SHA:
Remote verified SHA:
PR URL:
Files changed:
Implementation notes (no unverifiable adjectives):
API/schema changes:
Backward compatibility:
Before/after reproduction or demo:
Unit/build/Playwright test commands and outputs:
CI run URL and conclusion:
Performance before/after (or not measured):
Data backup/restore proof (if applicable):
Known residual defects:
Feature flags / rollback:
Explicit next task proposal (not started):
```

## 10. Reviewer protocol (ChatGPT)

After user says **“review TF-D01”** or **“check latest commit”**, fetch GitHub remote branch/PR/SHA; inspect full changed code and tests, compare against acceptance gate, check actual CI conclusion, verify no previously shipped capability regressed, and issue verdict. Reject if any requested effect is only documented, if backend data semantics changed silently, if evidence was not pushed, or if a reported P0 runtime fault lacks a meaningful Playwright/Windows repro. An approval is not a promise of broker/market performance.

Do not assume ChatGPT can watch the repo asynchronously. The user triggers each review here after the implementer pushes, unless a separately configured automation exists.

## 11. Release/recovery guardrails

- Immutable baseline tag: `baseline/tradeforge-0dcc2156` (create if repository policy allows), and a stable release checkpoint after approved milestones. Tags are not substitutes for verified data backups.
- Feature flags: `drawings_v2`, `indicator_instances`, `smt_advanced_v1`, `paper_oms`, `broker_practice`; flags default OFF for risky releases and preserve old reading compatibility.
- Migrations: additive vN, ability to read old records, no destructive automatic cleanup, dual read with parity where necessary; rollback is reader/feature flag + revert, not silent schema erasure.
- Test fixtures: stable SHA-verified demo candle/tick dataset and screenshots, off-repo real sample as permitted; prevent local flaky network dependencies in CI.
- Each API/serialization change must update shared client types, contract tests, documentation and version compatibility.
- No dead UI controls, silent catch blocks hiding active errors, unbounded arrays, stale async writes or duplicate order submissions.

## 12. Delivery and phase exit gates

**Phase A — make basic product work:** TF-000, D01, D02, U01, I01. No advanced features until drawing and chart stability are proven on actual browser workflows.

**Phase B — advanced research:** S01, I02. Maintain original SMT v2 as comparison baseline; no forward-looking indicator claims.

**Phase C — personalized learning and trading practice:** L01, P01; broker interfaces E01 separately after risk/data contracts.

**Phase D — broker readiness:** E02 only when a demo broker is supplied and verified. E03 only with explicit additional authorization after practice validation.

**Cross-cutting:** R01 is required before big data and execution release. No phase is accepted because a table says 'Implemented' or because CI compiles.

## 13. First concrete PR request

Start **TF-D01**, including the **TF-000 preflight** in the same focused PR: fetch exact current `origin/main`, capture baseline/test results and an isolated restore point, reproduce at least one concrete drawing/UI failure, and implement a proven fix for drawing placement with real browser regression coverage. Preserve existing chart and API behavior; do not include TF-D02 or unrelated fixes. Push branch and PR, provide the handoff, then stop. ChatGPT reviews the actual interactive result before authorizing TF-D02.
