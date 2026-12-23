# Implementation assignments

[Return to the plan](README.md) · [Stage graph and exact write scopes](stages.json)

## Dispatch rules

One coordinator controls the base, contracts, budget, merge order and rollback. Use up to two independent workers at once, one worktree and private test profile per worker. A lane is a slot. It may be used by another Codex worker when Gemini is unavailable. Workers do not delegate further. Keep one shared work budget and stop after the assigned reviewable patch. Do not start all ready tasks automatically.

- Pin the latest approved integration SHA. Use branches such as `codex/research-spec` and `codex/research-ref`. For every pair use the same base. Integrate one patch at a time, replay the second on the new base and rerun both affected checks. Release locks only after verification.
- `stages.json` gives the exact allowed output paths and initial check for each package. New files are proposed. A directory grants that subtree only. Shared API and schema wiring belongs to the specified integration stage. If another path is needed, split or amend the assignment before dispatch. No worker edits another worker's files, dependency locks, the active profile or shared branches.
- In each row below finish both slots before the next row by default. The JSON lists technical dependencies, so a free slot may pull a ready, disjoint task forward. A blocked external data source does not prevent fixture work. An unavailable prerequisite for a claimed result keeps that claim blocked.
- Use one PR per coherent change. Stage related pieces on an integration branch if the intermediate state cannot run independently. G1–G4 own end-to-end wiring, migration review, rollback, Journal updates and fresh CI. Keep v2 disabled until its applicable checks pass. Any release decision needs a reviewer other than the author. If unavailable, record self-review and keep independent sign-off pending.

## Two-slot schedule

| Order | Slot A | Slot B | Result |
|---|---|---|---|
| Start | BASE · coordinator | Idle | Verified branch, restore inventory and local work boundary |
| 1 | SPEC · Codex | REF · Gemini | Versioned contract and independently calculated examples |
| 2 | DATA · Codex | COST · Codex | Expected sessions and price economics |
| 3 | FEED · Codex | FACT · Codex | Dated provider and company evidence |
| 4 | SNAP · Codex | COVER · Gemini | Immutable features and coverage display |
| 5 | TIME · Codex | DESK · Codex | Prefix parity and evidence-based abstention |
| Gate | G1 · coordinator | Review only | Usable Data Center and as-of research slice |
| 6 | SIM · Codex | TRIAL · Codex | Execution and predeclared evaluation |
| 7 | FX · Codex | LOTS · Codex | Local work disposition and holdings checks |
| 8 | BOOK · Codex | Independent review of SIM and TRIAL | Atomic paper accounting |
| Gate | G2 · coordinator | Review only | Reconciled simulation and separately frozen experiments |
| 9 | NAUT · Codex | MODEL · Codex | Independent replay and model diagnostics |
| 10 | LEAN · Codex | MCP · Codex | Second implementation and permission checks |
| 11 | OPS · Codex | DIFF · Gemini | Recovery and comparison display |
| 12 | DRIFT · Codex | Independent review of split, pricing and engine differences | Reviewed monitoring policy |
| Gate | G3 · coordinator | Review only | Operator and assistant journeys |
| 13 | BLIND · Codex | LEARN · Gemini | Assessment service and lesson UI |
| Gate | G4 · coordinator | Review only | Complete blind learning journey |
| 14 | LOAD · Codex | RESTORE · Codex | Fault, performance and recovery evidence |
| Release | RELEASE · coordinator | Independent reviewer | Scoped go, hold or rollback |

**First bottleneck.** DATA feeds both FEED and FACT. Prioritize it over extra UI polish. FX is technically ready after BASE. Complete it early in a spare slot if possible. Decide whether to defer the local work or review it separately before BOOK touches common code. If FX is deferred, BOOK works against the merged base with the isolation decision recorded. Never treat a deferral as qualification of A–F.

## Gemini implementation brief

Gemini is a proposed coding contributor. It is separate from the runtime model experiments. The CLI is present locally. Its coding access, quota and project permissions were not tested. The installed `devkit auto` and `devkit gemini` commands classify short public issue titles only. Do not route code, prompts or private project data through them.

Use an approved coding environment with reviewed, shareable material only. Default to a detached sandbox containing the minimum synthetic contract and stub test harness. Keep uncertain or private inputs local with Codex. No provider exports, licensed bars, profiles, local diffs, credentials, actual account data, write tokens, deployments or direct pushes. Review returned code as an external patch. Codex runs the real checks in the integration worktree. On unavailable access, quota or inadequate evidence, assign the identical card locally without changing acceptance.

**Copy this handoff for one card at a time**

> Implement [ID] at [approved SHA] using only [allowed paths from stages.json]. Use [approved schema excerpt and synthetic rows]. Follow the existing component or test style in the supplied examples. No new dependencies, network calls, data writes, broker actions or unrelated edits. Return a patch, test names and results, one failing input that your change covers, unresolved assumptions and any paths you need beyond scope. Run [accept command] if the sandbox supports it. State what could not run. Stop after this card.

| Card | Provide | Require on return |
|---|---|---|
| REF | Written v1 formula, hand-calculable prices, clock conventions and expected failure categories. No implementation output as an oracle. | Synthetic JSON vectors and deterministic Python tests. Include a one-minute shift, rounding boundary, holiday and missing exit. Codex recalculates by hand and runs mutations. |
| COVER | Approved coverage response with missing, disputed, wrong venue, unknown calendar and empty examples. | Pure typed React component and Vitest checks. Show provenance, denominator, gaps and remedy. No fetching. G1 owns integration. |
| DIFF | Two comparable fake runs, an incompatible pair, unknown pricing and sparse cohorts. | Typed comparison view and tests for incompatible costs, disabled comparisons, insufficient evidence and keyboard-accessible details. G3 owns API and paging. |
| LEARN | Blind and revealed payloads as separate types, plus synthetic abstention and profitable violation examples. | Accessible response and reveal components, tests and one lesson. Initial markup contains no outcome. G4 handles persistence, reload and chart linkage. |

## Work packages and evidence

Each bullet defines the minimum evidence in addition to the command in the graph. Run focused checks against the exact change. Include an adverse case and proof that the assertion detects a deliberate fault. Use only isolated test inputs. If a card already has working coverage, provide the evidence and limit changes to the missing delta.

### BASE · Coordinator

Capture HEAD, origin/main, dirty and untracked paths, workflow links, store bindings and a private restore inventory. Verify application, archive and separate paper storage can be reopened in an isolated profile. Record missing prerequisites explicitly. Freeze the public study IDs and one written fixture convention. Deliver a redacted baseline note and clean worktree map.

**Write scope**

`docs/implementation/research-portfolio/baseline.md`

```bash
git status -sb &&
git rev-parse HEAD &&
git diff --check
```

### SPEC · Codex · after BASE

Define v1 and v2 envelopes, clocks, nullability, rejection taxonomy, authority flags and additive evolution. Include examples for a morning decision with an unavailable exit and a wrong-venue lookup. Test canonical round trips, invalid clock order, duplicate identities and v1 compatibility. Publish the coverage, comparison and blind-view types before delegating UI work.

**Write scope**

`research_backend/app/markets/research_contracts.py`, `research_backend/tests/test_research_contracts.py`, `docs/research/CASH_LAB.md`, `docs/research/research-v2.schema.json`

```bash
python -m pytest -q research_backend/tests/test_research_contracts.py research_backend/tests/test_research_lab.py
```

### REF · Gemini · after BASE

Build tiny independent fixtures for paise arithmetic, side, day rollover, shifted fills and missing bars. Keep synthetic fixtures out of reported returns. Pin the v1 economic invariants in the public workflow at G1. Never auto-refresh expected outputs from the code under test.

**Write scope**

`research_backend/tests/research_cases.json`, `research_backend/tests/test_research_reference.py`

```bash
python -m pytest -q research_backend/tests/test_research_reference.py
```

### DATA · Codex · after SPEC, REF

Generate a calendar × dated instrument inventory before reading bars. Track ticker reuse, ISIN changes, suspensions, index entry and removal, sector changes, mergers, splits, bonuses, dividends and delisting. Version raw and adjusted series separately. Verify an entirely absent day, later correction, duplicate, transfer and closed or unknown day. Reopening a prior manifest returns its original evidence.

**Write scope**

`research_backend/app/markets/research_inputs.py`, `research_backend/app/markets/company_history.py`, `research_backend/app/markets/company_evidence.py`, `research_backend/app/markets/archive_coverage.py`, `research_backend/app/markets/research_coverage.py`, `research_backend/tests/test_research_coverage.py`

```bash
python -m pytest -q research_backend/tests/test_research_coverage.py research_backend/tests/test_company_history.py research_backend/tests/test_archive_coverage.py
```

### COST · Codex · after SPEC, REF

Resolve exactly one tariff by venue, product, side and effective day. Record reference, rounding, fee components, slippage and whether spread is embedded. Reject overlaps and gaps in strict mode. Keep undated v1 estimates labelled. Reconcile buys, sells and partials at tariff and rounding boundaries. Statement verification stays pending until permitted redacted evidence matches.

**Write scope**

`research_backend/app/markets/research_costs.py`, `research_backend/app/markets/portfolio.py`, `research_backend/app/agent_charges.py`, `research_backend/tests/test_research_costs.py`

```bash
python -m pytest -q research_backend/tests/test_research_costs.py research_backend/tests/test_portfolio.py
```

### FEED · Codex · after DATA

For each of five prior sessions and the sector index emit source, venue, calendar, issuer, membership, missing minutes and eligibility reason. Align wall-clock minutes. Check matching identity and provider for Kite and Upstox separately. Preserve Yahoo isolation and operator-declared provenance. Test a short week, late open, missing fifth day, resolved and unresolved revisions, wrong exchange, stale membership and calendar correction.

**Write scope**

`research_backend/app/agent_participation.py`, `research_backend/app/agent_pairs.py`, `research_backend/app/markets/research_inputs.py`, `research_backend/app/markets/instrument_registry.py`, `scripts/research_lab.py`, `research_backend/tests/test_research_lab.py`

```bash
python -m pytest -q research_backend/tests/test_agent_participation.py research_backend/tests/test_research_lab.py
```

### FACT · Codex · after DATA

Select evidence by issuer and macro scope before per-scope caps. Expose omitted counts. Test an issuer buried behind 512 unrelated events. Track published, received and effective dates, quarterly corrections, fiscal units, comparable peers, expectation source and adverse business effects. Deduplicate headlines. Show missing or unsuitable ratios explicitly. Test late filings, a zero denominator and incomparable leverage.

**Write scope**

`research_backend/app/markets/intelligence.py`, `research_backend/app/markets/filing_import.py`, `research_backend/app/markets/financials.py`, `research_backend/app/markets/research_facts.py`, `research_backend/tests/test_research_facts.py`

```bash
python -m pytest -q research_backend/tests/test_research_facts.py research_backend/tests/test_equity_research.py
```

### SNAP · Codex · after FEED, FACT

Reuse the feature cache for exact matches and persist source references separately. Key by instrument, venue, timeframe, revision, definition, warm-up, cutoff and availability. Separate intraday volume and five-session relative volume. Check full versus incremental replay, eviction, correction, rewind and unrelated-symbol invariance under the existing study caps.

**Write scope**

`research_backend/app/markets/research_features.py`, `research_backend/app/markets/feature_cache.py`, `research_backend/app/markets/research_lab.py`, `research_backend/tests/test_research_features.py`

```bash
python -m pytest -q research_backend/tests/test_research_features.py research_backend/tests/test_feature_cache.py
```

### COVER · Gemini · after FEED, FACT

Render the expected and observed counts, provider and venue, time semantics, provenance, revision, exclusions and corrective action. Distinguish an empty result, a closed date and a failed request. Cover narrow screens and long text. Consume provided props only.

**Write scope**

`frontend/src/ResearchCoverage.tsx`, `frontend/src/ResearchCoverage.test.tsx`

```bash
npm --prefix frontend test &&
npm --prefix frontend run build
```

### TIME · Codex · after SNAP

Split streaming decisions from full-day quality filters and later outcomes. Test an absent afternoon minute, a missing exit, delayed peer, late correction, varied warm-up and reversed worker completion. Compare full, partitioned and incremental prefixes including the bar before first eligibility. Cover schema 2/3, Indian cash, CRT, Midnight and strict SMT with absent arrival times. Fail unsupported combinations explicitly.

**Write scope**

`research_backend/app/markets/research_stream.py`, `research_backend/app/markets/research_lab.py`, `research_backend/app/strategy_parity.py`, `research_backend/tests/test_research_prefix.py`, `research_backend/app/evaluation_pool.py`

```bash
python -m pytest -q research_backend/tests/test_research_prefix.py research_backend/tests/test_strategy_parity.py research_backend/tests/test_parity_crt.py research_backend/tests/test_parity_midnight.py
```

### DESK · Codex · after SNAP

Assemble typed structure, volume, company, macro and risk findings from the same evidence IDs. Include measured values, contrary evidence, missing inputs, invalidation and abstention. Test strong news with weak volume, contradictory filings, worsening cash conversion and embedded instructions. Optional explanations must preserve the deterministic decision, figures and vetoes.

**Write scope**

`research_backend/app/markets/research_specialists.py`, `research_backend/app/agent_explain.py`, `research_backend/tests/test_research_specialists.py`

```bash
python -m pytest -q research_backend/tests/test_research_specialists.py research_backend/tests/test_agent_explain.py
```

### G1 · Coordinator · after TIME, DESK, COVER, COST

Wire the versioned read API, Data Center, opt-in research mode and scheduled specialist snapshot. Test the missing-day journey, stale requests, venue reset and unchanged v1 reads. Extend public workflow triggers to shared calendar, history, fees, importer, engines, locks and affected UI. Publish a redacted coverage report and a v1/gap comparison. Test additive migrations and query plans on both stores.

**Write scope**

`research_backend/app/markets/research_routes.py`, `research_backend/app/markets/routes.py`, `frontend/src/DataCenter.tsx`, `frontend/src/ResearchLab.tsx`, `research_backend/app/markets/store.py`, `tradeforge/postgres.py`, `.github/workflows/research-lab.yml`, `research_backend/app/method_index.jsonl`, `frontend/e2e/research-coverage.spec.ts`, `scripts/postgres_migrate.py`, `research_backend/app/markets/automation.py`, `scripts/research_lab.py`

```bash
python -m pytest -q research_backend/tests/test_research_lab.py tests/test_postgres_adapter.py &&
npm --prefix frontend run build &&
npm --prefix frontend run e2e -- research-coverage.spec.ts --workers=1 --retries=0
```

### SIM · Codex · after G1

Implement historical long and short simulation with explicit direction filters before ranking. Distinguish assumed, eligible and forbidden shorts. Check market phase, price bands, quantity, depth, latency, participation and closing restrictions. Test partial entry, rejection, cancellation, gap, forced cover and unresolved close. Missing quotes prevent an executable-fill claim.

**Write scope**

`research_backend/app/markets/research_execution.py`, `research_backend/app/markets/research_lab.py`, `research_backend/tests/test_research_execution.py`

```bash
python -m pytest -q research_backend/tests/test_research_execution.py research_backend/tests/test_india_paper_regressions.py
```

### TRIAL · Codex · after G1

Register every attempted variant, including failures and discards, before reading outcomes. Pin strategy, eligible panel, thresholds, training windows, horizon, embargo, baseline, costs and stop rules. Reject duplicate opportunities and overlapping labels. Freeze an FX P2 replication per feed with an examined-period register. Test manifest reconstruction and refusal to reuse a sealed period.

**Write scope**

`research_backend/app/candidate_trials.py`, `research_backend/app/walk_forward.py`, `research_backend/app/markets/research_trials.py`, `scripts/research_fx.py`, `research_backend/tests/test_research_trials.py`, `docs/research/protocols`, `scripts/research_replication.py`

```bash
python -m pytest -q research_backend/tests/test_research_trials.py research_backend/tests/test_candidate_trials.py research_backend/tests/test_walk_forward.py &&
python -m scripts.research_fx
```

### FX · Codex · after BASE

Write a disposition for the local A–F comparison, rejected watch, quote timing, retest and attempt reset. If deferred, document the protected paths and clean-base assumptions. If integrated later, require its own reviewed PR, repeat BASE and run the local comparison and rejected-watch tests. Reconcile shared observation digests, six isolated ledgers, pauses, model timeouts and restart. Hypothetical overlaps never change the original desk.

**Write scope**

`docs/implementation/research-portfolio/fx-review.md`

```bash
git diff --check &&
python -m pytest -q research_backend/tests/test_agent_live_ai.py research_backend/tests/test_paper_runtime.py
```

### LOTS · Codex · after SIM

Exercise existing swing and investment lots with corporate actions, overnight gaps, partial sales, dividends, financing and delisting. Verify thesis, benchmark, before/after exposure, costs and rejections in a proposed rebalance. Prove intraday reset leaves these books unchanged.

**Write scope**

`research_backend/app/holdings_engine.py`, `research_backend/app/holdings_actions.py`, `research_backend/app/invest_rebalance.py`, `research_backend/tests/test_holdings.py`, `research_backend/tests/test_investment.py`

```bash
python -m pytest -q research_backend/tests/test_holdings.py research_backend/tests/test_investment.py
```

### BOOK · Codex · after SIM, FX

Adapt the persistent paper account to an isolated v2 book. Atomically reserve cash, risk, slot, issuer and sector capacity. Order simultaneous requests deterministically, recheck at fill and value open risk using fresh executable marks. Keep stops, attempts, loss locks and unresolved exposure across restart. Race two workers for one slot, retry partial fills, then independently reconstruct balances, drawdown and event hashes.

**Write scope**

`research_backend/app/paper_ledger.py`, `research_backend/app/paper_orders.py`, `research_backend/app/paper_budget.py`, `research_backend/app/paper_session.py`, `research_backend/app/paper_goals.py`, `research_backend/app/paper_runtime.py`, `research_backend/app/paper_cycle.py`, `research_backend/app/markets/paper_quotes.py`, `research_backend/app/research_book.py`, `research_backend/tests/test_research_book.py`

```bash
python -m pytest -q research_backend/tests/test_research_book.py research_backend/tests/test_paper_session.py research_backend/tests/test_paper_runtime.py research_backend/tests/test_paper_goals.py
```

### G2 · Coordinator · after TRIAL, BOOK, LOTS

Integrate execution, reservations, trial IDs, chart overlays, reason codes and receipts. Reconcile one long and one short from decision through fees, cover and journal. Verify a stale mark or unfillable cover blocks conflicting activity after restart. Require zero unexplained paise or unit differences and no change to the original desk. Keep v1 and interactive permissions unchanged.

**Write scope**

`research_backend/app/markets/research_routes.py`, `research_backend/app/markets/store.py`, `frontend/src/ResearchLab.tsx`, `frontend/src/PaperCharts.tsx`, `research_backend/app/paper_charts.py`, `research_backend/tests/test_research_integration.py`, `research_backend/app/method_index.jsonl`, `research_backend/app/markets/research_lab.py`, `scripts/postgres_migrate.py`, `tradeforge/postgres.py`

```bash
python -m pytest -q research_backend/tests/test_research_integration.py research_backend/tests/test_paper_charts.py &&
npm --prefix frontend run e2e -- paper-charts.spec.ts paper-controls.spec.ts --workers=1 --retries=0
```

### NAUT · Codex · after G2

Retain the scheduled-fill reference. Add a separate raw-input path that derives a frozen signal independently without native orders. Define latency, queue, participation, partial and session-close conventions. Export the first difference by signal, time, side, quantity, price, fee and balance. Detect a one-bar shift, thin book, zero volume and gap. Run the isolated worker on pinned fixtures.

**Write scope**

`scripts/research_nautilus.py`, `scripts/research_lab.py`, `research_backend/tests/test_research_nautilus.py`

```bash
python -m pytest -q research_backend/tests/test_research_nautilus.py
```

### MODEL · Codex · after G2

Build a dated all-eligible panel with non-trades, missing outcomes and exclusion reasons. Compare native, no-action, mean, linear and Qlib/LightGBM on the same opportunity set and constraints. Fit transforms inside training. Report per-fold seed, support, turnover, costs, net, drawdown, prediction error and uncertainty. Flag empty and constant folds. Test a leak, tie and stress failure.

**Write scope**

`scripts/research_engines.py`, `scripts/research_panel.py`, `research_backend/app/agent_rank.py`, `research_backend/app/agent_selection.py`, `research_backend/tests/test_research_panel.py`

```bash
python -m pytest -q research_backend/tests/test_research_panel.py research_backend/tests/test_agent_selection.py research_backend/tests/test_agent_rank.py
```

### LEAN · Codex · after NAUT

Use the frozen specification and raw bars independently of native and Nautilus decisions. Map exchange hours, UTC conversion, action dates and effective fees in .NET. Compare decisions before fills and balances. Require exact integer results under equal conventions. Verify holiday, short day, fee change, missing minute and an intentionally wrong schedule. Keep documented model differences visible.

**Write scope**

`tools/LeanCheck`, `scripts/research_lean.py`, `research_backend/tests/test_research_lean.py`

```bash
dotnet build -c Release tools/LeanCheck &&
python -m pytest -q research_backend/tests/test_research_lean.py
```

### MCP · Codex · after G2

Constrain direction before portfolio admission for side-only previews. Preserve a clearly named mixed-run filter if needed. With one slot, let a long displace a short in mixed mode and prove the short remains independently eligible in short-only mode. Add counts, paging, truncation, time and byte limits. Exercise all eleven tools with malformed IDs, wrong venue, oversized responses and offline server. Compare ledger, report and schedule state before and after.

**Write scope**

`scripts/research_mcp.py`, `research_backend/app/markets/research_preview.py`, `research_backend/app/markets/research_routes.py`, `research_backend/tests/test_research_preview.py`, `tools/tests/test_research_mcp.py`, `research_backend/app/markets/research_lab.py`

```bash
python -m pytest -q research_backend/tests/test_research_preview.py &&
.venv-research/bin/python -m unittest discover -s tools/tests
```

### OPS · Codex · after G2

Extend existing leases and claims with durable intent, settings revision, retry budget, missed-window reason, heartbeat and generation checks. Separate collection, publication and delivery. Exercise two owners, kill after publication, changed settings, holiday, shortened session, DST, expired auth, rate limit, disk and store outages. Reject stale tokens. Require one publication or explicit skip and no duplicate alert on retry.

**Write scope**

`research_backend/app/job_ownership.py`, `research_backend/app/venue_clock.py`, `research_backend/app/markets/automation.py`, `research_backend/app/event_store.py`, `research_backend/app/event_transitions.py`, `scripts/supervisor.py`, `research_backend/tests/test_research_jobs.py`, `research_backend/app/markets/stream_plan.py`, `tests/test_supervisor.py`

```bash
python -m pytest -q research_backend/tests/test_research_jobs.py research_backend/tests/test_automation.py tests/test_supervisor.py
```

### DIFF · Gemini · after MODEL, LEAN

Show comparable cohorts, manifest differences, missingness, rejection mix, slippage, uncertainty and baseline deltas. Prevent pooled results across incompatible feeds, horizons, tariffs or universes. Display insufficient evidence and stale states without promoting a model. Supply pure rendering tests.

**Write scope**

`frontend/src/ResearchComparison.tsx`, `frontend/src/ResearchComparison.test.tsx`

```bash
npm --prefix frontend test &&
npm --prefix frontend run build
```

### DRIFT · Codex · after MODEL, LEAN, OPS

Define minimum observations, alert persistence and cooldown before sampling. Measure false alarms on stationary data and detect an injected change. Separate rule rejection, operational miss, unpriced outcome and fill failure. Replay competing alternatives under the same budget. Record pause, human decision, next-session version and reversal. Preserve active positions and the existing movement-filter policy.

**Write scope**

`research_backend/app/markets/research_monitor.py`, `research_backend/app/walk_review.py`, `research_backend/app/paper_activation.py`, `research_backend/app/shadow_review.py`, `research_backend/tests/test_research_monitor.py`, `research_backend/app/shadow_outcomes.py`

```bash
python -m pytest -q research_backend/tests/test_research_monitor.py research_backend/tests/test_paper_activation.py research_backend/tests/test_shadow_review.py
```

### G3 · Coordinator · after DRIFT, DIFF, MCP

Integrate searchable run history, differences, engine reports, drift, risk and job state with consistent API and MCP IDs. Test saved-study paging over 50 rows, refresh, deep links, offline errors, provider change, empty BSE and delayed responses. Ensure multiple reports with the same dates remain distinguishable. Verify read-only tools, external text isolation and history integrity.

**Write scope**

`research_backend/app/markets/research_routes.py`, `frontend/src/ResearchLab.tsx`, `frontend/src/EventInbox.tsx`, `scripts/research_lab.py`, `.github/workflows/research-lab.yml`, `frontend/e2e/cash-lab.spec.ts`, `research_backend/app/method_index.jsonl`, `research_backend/app/markets/store.py`, `scripts/postgres_migrate.py`, `tradeforge/postgres.py`

```bash
npm --prefix frontend run build &&
npm --prefix frontend run e2e -- cash-lab.spec.ts event-inbox.spec.ts --workers=1 --retries=0
```

### BLIND · Codex · after G3

Build a server-side blind projection that excludes future candles, outcome IDs, later evidence and prior answers until reveal. Bind response, chart, cutoff, evidence and revision. Score context, trigger, invalidation, costs, risk and abstention independently of return. Test alternate endpoints, reload, restart and repeated submission.

**Write scope**

`research_backend/app/practice.py`, `research_backend/app/practice_cases.py`, `research_backend/app/journal_pages.py`, `research_backend/app/research_lessons.py`, `research_backend/tests/test_research_lessons.py`

```bash
python -m pytest -q research_backend/tests/test_research_lessons.py research_backend/tests/test_practice.py research_backend/tests/test_practice_cases.py
```

### LEARN · Gemini · after G3

Create one guided example and one blind exercise with a correct abstention and a profitable rule violation. Show the specific error, one next exercise and the exact chart after reveal. Cover long, short, missing data and loss states. Use accessible controls and synthetic sources.

**Write scope**

`frontend/src/ResearchPractice.tsx`, `frontend/src/ResearchPractice.test.tsx`, `docs/research/CASH_PRACTICE.md`

```bash
npm --prefix frontend test &&
npm --prefix frontend run build
```

### G4 · Coordinator · after BLIND, LEARN

Connect real permitted sessions to Journal search, evidence links, practice and chart return. Test no future information in responses, DOM or cached state before reveal. Reopen a case across restart. Verify alias and version lookup, worked examples, demonstrations, linked change lessons, generated index and curriculum coverage.

**Write scope**

`frontend/src/Practice.tsx`, `frontend/src/MethodLibrary.tsx`, `research_backend/app/curriculum.py`, `research_backend/app/method_lessons.py`, `research_backend/app/method_index.jsonl`, `frontend/e2e/cash-practice.spec.ts`, `research_backend/app/markets/store.py`, `scripts/postgres_migrate.py`, `tradeforge/postgres.py`

```bash
python -m scripts.build_method_index --check &&
npm --prefix frontend run e2e -- cash-practice.spec.ts method-library.spec.ts --workers=1 --retries=0
```

### LOAD · Codex · after G4

Exercise rolling capture, four-symbol cursors, stale peers, reconnect, duplicate events, process kills and low space. Compare bounded shards with unsharded output. Dispatch the existing manual load workflow on the chosen revision. Report resource and accounting evidence separately from any uninterrupted endurance run.

**Write scope**

`scripts/qualification_sessions.py`, `scripts/qualification_faults.py`, `scripts/qualification_ledger.py`, `scripts/qualification_run.py`, `.github/workflows/market-load.yml`, `research_backend/tests/test_research_recovery.py`, `research_backend/app/markets/stream_store.py`, `research_backend/app/markets/stream_integrity.py`

```bash
python -m pytest -q research_backend/tests/test_research_recovery.py research_backend/tests/test_qualification_sessions.py research_backend/tests/test_qualification_faults.py
```

### RESTORE · Codex · after G4

Restore a consistent PostgreSQL export and separate archives, calendars, model versions and paper receipts into a clean isolated target. Test an interrupted import, corrupt manifest, missing sidecar, duplicate delivery and rollback to compatible code. Reconstruct event sequences, unknowns, reservations and balances. Keep private evidence outside the checkout.

**Write scope**

`scripts/forex_backup.py`, `scripts/verify_postgres_migration.py`, `docs/research/CASH_RECOVERY.md`, `tests/test_research_restore.py`, `scripts/postgres_archive.py`

```bash
python -m pytest -q tests/test_research_restore.py tests/test_postgres_adapter.py
```

### RELEASE · Coordinator · after LOAD, RESTORE

Publish a redacted review record with the precise SHA, versions, run links, counts, skips, discrepancies, approved capabilities, withheld claims, reviewer and rollback owner. Require all in-scope gates and independent sign-off. Unverified prerequisites narrow release scope. No broker or live approval is conveyed.

**Write scope**

`docs/implementation/research-portfolio/release.md`

```bash
git diff --check &&
python -m scripts.build_method_index --check &&
npm --prefix frontend test &&
npm --prefix frontend run build
```
