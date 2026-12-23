# TradeForge implementation plan after PR #124

**Decision record · 23 December 2026 · [G1 evidence](g1.md) · [G2–G4 evidence](integration.md) · [Stage status](stages.json) · [Release decision](release.md) · Research and paper simulation only**

[Work assignments](ASSIGNMENTS.md) · [Machine-readable stages](stages.json) · [Cash lab reference](../../research/CASH_LAB.md) · [Original backlog](../../MULTI_MARKET_BACKLOG.csv)

## Start here

**Ship the ability to explain a missing session before expanding the strategy set.** Today a valid morning decision can disappear because an afternoon minute is absent. Make the expected universe explicit, preserve what was knowable at the decision, then reconcile the paper account before comparing strategies. Keep the February 2021 study reproducible unchanged.

The first deliverable is a reviewable slice from calendar through Data Center. Selecting a missing day should show the expected issuer, provider, evidence available at the cutoff, reason for exclusion and next corrective action. Replaying an earlier cutoff must reproduce its decision even after an afternoon gap or later correction.

| Decision now | Evidence required to advance |
|---|---|
| **Merged software baseline** | Start from [`a696f47`](https://github.com/uvelan/TradeForge/commit/a696f47287f6e7c493a70b217dda5abb8e00cbe5) on remote main. Keep the chart regression in CI. |
| **First implementation** | See the [verification record](progress.md) for the isolated baseline, contracts, independent examples and remaining G1 work. |
| **Research expansion is conditional** | Mocked and public cases can proceed. Qualify actual venue, provider, clock, tariff and data rights separately. An unavailable source stays explicitly unverified. |
| **Strategy promotion remains blocked** | Require a frozen protocol, untouched evidence, reconciled economics, stress results and an independent paper decision. A successful software release can report no eligible model. |
| **Unattended operation remains unqualified** | Separate recovery, long-duration, provider and delivery evidence is required. Existing opt-ins and interactive ownership remain intact. No live orders or pilot in this plan. |

## What changed since the assessment

The supplied *TradeForge Implementation Plan and Assessment* reviewed `bb60c9f` against `d1688af`. Its direction on causal data, realistic execution and independent validation still applies. Its draft decision and opening layout ticket are historical. [PR #124](https://github.com/uvelan/TradeForge/pull/124) merged after [`43b9654`](https://github.com/uvelan/TradeForge/commit/43b9654a27148a31877a22d51d737ef5a3861424). The merge tree matched the tested head.

- [Linux PR checks](https://github.com/uvelan/TradeForge/actions/runs/51299316781) passed all six jobs. Backend recorded 4,071 passes and two skips requiring the private T10 EURUSD and GBPUSD archive. The browser shards passed 205 and 195 tests. The 392 px overflow came from a stale canvas width during resize. The fix contains the canvas and checks it settles within two pixels. Retain both assertions.
- [Public research check](https://github.com/uvelan/TradeForge/actions/runs/51299316807) passed at the same PR head. Each engine matched 28 supplied fills. The merge also repaired holiday-week boundaries, reviewed-revision selection, changed prior schedules and same-clock volume alignment. Extend this coverage with receipts and edge cases.
- The local working copy was on `d1688af` with 19 modified and six untracked files, including the local `docs/FX_COMPARISON.md`, Live AI, provider clocks, paper controls and Vite. The FX comparison guide is local only. Start from a fresh worktree at the verified remote SHA. Keep the current checkout intact. Do not silently pull those files into a research branch.
- The [multi-market roadmap](../../MULTI_MARKET_IMPLEMENTATION_PLAN.md) was estimated at `3f02451`. Its CSV still labels 31 rows planned and two gated. Existing code covers parts of most rows. Treat the crosswalk below as verification and integration scope. Re-estimate the deltas after G1. Adding the original estimates to the assessment would count work twice.

This is a source and evidence review. It does not certify the active database, broker accounts, market-data licenses, delivery channels, GPU availability or strategy performance.

## Architecture decisions for this installation

| Existing path | Implementation decision |
|---|---|
| [Windows + WSL PostgreSQL 16](../../postgresql.md) | Keep Windows API, MT5 and provider integrations. The documented migrated profile uses PostgreSQL research, catalog and cache stores. Confirm actual bindings privately. Files, Parquet, calendars, paper history and external receipts need separate backup. SQLite remains useful for portable tests. Test both stores and watch for legacy JSON queries materializing whole tables in memory. Use migration tooling for DDL. |
| [Coverage](../../ARCHIVE_COVERAGE.md), company history, `market_hours`, cash revisions | Reuse calendar, instrument registry, history digests and dispute selections. The existing India preview starts in 2022 with 12 identities and 90 days. The 2021 sample stays a pinned historical fixture. Shard larger eligible requests, retain warm-up separately, deduplicate by canonical keys and compare with a small unsharded result. Unknown calendar days remain unknown. |
| [Cash lab](../../research/CASH_LAB.md) and `desk_report` | Preserve v1 daily reset, 30-minute windows, future settlement labels, optional short assumptions and immutable reads. Introduce opt-in v2 with separate versioned records, a read-only comparison path and an independent as-of evaluator. Keep the 50-symbol, 500-session and 366-day study bounds. Return explicit overflow and pagination metadata. |
| [Paper ledger](../../PAPER_LEDGER.md), [evaluation](../../PAPER_EVALUATION.md), [holdings](../../PAPER_HOLDINGS.md) | Reuse reservation, episode, lock and replay logic through an isolated simulation adapter. Keep INR and USD pools separate. Keep holdings, intraday, historical USD sessions and local FX experiments in distinct books. No second authoritative ledger, cross-book financing or change to the long-only Indian interactive rule. |
| [Supervisor](../../SUPERVISOR.md) and [ownership](../../SCHEDULE_OWNERSHIP.md) | Keep the headless service observation-only with explicit transfers. Managed India routines require external refresh and coaching disabled. Preserve interactive ownership of recording and paper starts. Keep downloads under their own queue. Improve observability and recovery inside these boundaries. |
| [Candidate trials](../../CANDIDATE_TRIALS.md), [shadow](../../SHADOW_REVIEW.md), [walk-forward](../../WALK_FORWARD.md), [activation](../../PAPER_ACTIVATION.md) | Reuse trial, ranking and shadow semantics. The existing movement-filter study samples reserved opportunities with its own 150-session design. Keep it separate from the all-candidate panel, the FX comparison and any new frozen protocol. No new auto-activation path. |
| [Journal](../../LEARNING_JOURNAL_IMPLEMENTATION.md) and [explanations](../../AGENT_EXPLANATIONS.md) | Add a worked case, contrary case, explanation, original cutoff and practice link at each integration. Regenerate the index under one owner. Existing inventory size is a regression reference. Test whether a learner can complete the task. |

### Contracts frozen in SPEC

Use additive logical records. Prefer an existing store and content-addressed payload before proposing a new table. Publish a versioned schema, two valid examples and invalid cases. Keep UTC milliseconds, integer money with currency and scale, integer quantities, explicit nulls and deterministic canonical ordering. Include schema and policy versions in digests. Distinguish an event's effective time, publication, first local receipt and revision recording time.

| Record | Required keys and invariants |
|---|---|
| Coverage row | Venue, session, instrument, issuer, ISIN, provider, interval, calendar and listing revisions, timestamp convention, source class, raw hash, expected/observed minutes, gaps, status and reason. One row per expected key even with no bars. Report unknown calendar dates separately. |
| Evidence and feature | Version, units, instrument, provider revision, timeframe, cutoff, availability clock, ordered source IDs, warm-up range and digest. Never use an active head that arrived after a strict cutoff. Corrections append a revision. Cache eviction leaves saved inputs readable. |
| Trial and run | Immutable code/engine versions, dataset manifest, strategy, settings, allowed direction, trial family, seed, cost and risk policy, universe and cutoffs. Repeating identical content returns the same logical ID. Keep operational timestamps outside deterministic identity. |
| Decision and outcome | Run, instrument, cutoff, signal ID, feature refs, reason, eligibility, intent and event sequence. Store later fills and shadow outcomes separately. Never turn missing prices into zero P&L. Enforce `order_authority=false` and blocked promotion on research records. |
| Book event | Book, currency, intent, command/fill ID, parent revision, signed quantity, price, cost breakdown, reserved downside, equity, status and event hash. Atomically check version, reserve and append. Identical retries are idempotent. Reject changed payloads under reused keys. |
| Job and delivery | Venue, session, task, settings digest, generation, deadline, attempt, claim, publication and delivery ID. Fence stale workers and record late cutoff. Deduplicate delivery separately from computation. |
| Review | Run and decision ID, learner or operator revision, cutoff, allowed evidence, response, reveal state, outcome refs and next review. Keep answers append-only. Withhold outcomes server-side until reveal. |

**Two clocks and two denominators.** Publish a decision-time view and an ex-post completeness view. At time t use only closed bars, available peers and information visible by t under the selected clock. Retrospective publication-only research is explicitly labelled. Require observed arrival for strict FX peer confirmation. Group expected rows as complete, partial, missing, disputed or explicitly ineligible, with unknown dates outside a certified denominator. Reconcile all rows and all decisions. An afternoon gap may change a later settlement to unresolved. It cannot erase a morning decision. Keep the historical v1 complete-session filter for reference only.

**Scale.** Bound workers and queues, cap response bytes and records, keep immutable read snapshots and one writer per account. Aggregate before serving the UI. Benchmark native indexed queries against fallback projections on both stores. Report queue depth, oldest backlog, lock wait, p50/p95/p99, peak RSS and disk. On stale evidence, lost ownership or insufficient space, stop admissions, retain exposure and record the reason.

## Scope and traceability

The two ID systems describe different things. TF-AI numbers refer to assessment workstreams. P and J numbers are the existing repository backlog. Rows below assign responsibility without declaring any item complete.

| Assessment | Delivery cards | Evidence that closes the gap |
|---|---|---|
| TF-AI-01 · provider participation | DATA, FEED, COVER | Five-session and matching-index receipts with per-gap reasons, exchange and provenance |
| TF-AI-02 · historical identity | DATA, LOTS | Expected-session denominator, identity intervals and corporate action replay |
| TF-AI-03 · filings and events | FACT, DESK | As-of evidence, missingness, comparability and news-flood test |
| TF-AI-04 · features | SPEC, SNAP, TIME | Versioned feature snapshots and deterministic prefix equivalence |
| TF-AI-05 · specialists | DESK, G1 | Linked opposing evidence, abstention and immutable risk veto |
| TF-AI-06 · model selection | TRIAL, MODEL | Purged folds, locked baselines, all eligible candidates and uncertainty |
| TF-AI-07 · independent execution | NAUT, G3 | Independently derived signals and first-difference trace |
| TF-AI-08 · cash long and short | COST, SIM, BOOK | Eligibility, fill lifecycle, costs, unresolved cover and restart |
| TF-AI-09 · leakage | TIME, TRIAL | Afternoon-gap regression, late evidence and sealed period checks |
| TF-AI-10 · portfolio | BOOK, LOTS, G2 | Atomicity, marked risk, lock persistence and independent reconstruction |
| TF-AI-11 · operations | OPS, LOAD, RESTORE | Fenced publication, bounded recovery and distinct delivery receipts |
| TF-AI-12 · assistant | MCP, G3 | Eleven constrained tools, pre-admission direction and no-write tests |
| TF-AI-13 · LEAN | LEAN, G3 | Raw signal and tariff parity including calendar anomalies |
| TF-AI-14 · drift | DIFF, DRIFT, G3 | Matched comparison, injected shift, false alarms and manual review |
| TF-AI-15 · coach | BLIND, LEARN, G4 | Cutoff-safe cases, rubric, linked answers and revision history |

### All 33 legacy rows

| Roadmap group | Accountable stages and scope |
|---|---|
| P0-01, P0-02 | BASE and RESTORE own recovery. DATA and COVER own expected inventory and resumable gap requests. |
| P1-01, P1-02, P1-03 | OPS owns supervisor intent and leases. OPS and LOAD prove stale login, lost worker, disk and database incident visibility and recovery. |
| P2-01, P2-02, P2-03 | DATA and FEED own identity and clocks. LOAD verifies rolling capture and cursors. SNAP and TIME own cache and late-peer behavior. |
| P3-01, P3-02, P3-03 | BOOK owns reservations, episodes, limits and emergency stops. SIM and G2 verify executable side, latency and charges across four FX instruments and Indian cash. |
| P4-01, P4-02 | OPS owns outbox retries. G2 and LOAD compare chart markers with ledger history during resize, zoom, rewind and reconnect. |
| P5-01, P5-02, P5-03 | SPEC and TIME own compatibility and cross-engine parity. TIME and BOOK verify bounded evaluation and stable ranking under shuffled completion. |
| P6-01, P6-02, P6-03 | DATA and FACT own historical records. LOTS verifies carry, entitlements, thesis, benchmark and paper rebalance proposals. |
| P7-01, P7-02, P7-03 | TRIAL registers attempts. MODEL tests ranking and abstention. DESK compares optional local explanations for factual support, abstention, latency and resource use. |
| P8-01, P8-02, P8-03 | DRIFT and TRIAL own shadow and walk-forward evidence. DRIFT and G3 verify next-session controls and rollback. |
| J-01, J-02, J-03, J-04 | BASE inventories existing lessons. G1–G3 update links. BLIND, LEARN and G4 verify practice, observation-only behavior and curriculum closure. |
| P9-01, P9-02 | LOAD owns performance and faults. RESTORE and RELEASE own recovery and independent release evidence. |
| P10-01, P10-02 | **Outside execution graph.** Broker feasibility needs separate provider-specific permission, entitlement and statement review. A supervised live pilot needs separate authorization and release. Neither follows automatically from RELEASE. |

## Experiment decisions

**Preserve the reference before adding any challenger.** The following are historical results from the supplied assessment, repository reports and PR checks. No new market experiment was run for this plan.

| Family | Proposed next step |
|---|---|
| Public NSE breakout | Keep INFY and HDFCBANK, 1–5 February 2021, 10 sessions, 3,750 bars, 110 windows and 14 trades as a regression case. Gross −2,160 paise less 2,070 fees and 1,180 slippage equals **−5,410 paise**. At twice the slippage expect −6,579. Preserve nine longs, five shorts, one winner, 64 inside-range, 30 weak-volume and two concentration rejections. Any unexplained difference stops v1 acceptance. |
| Indian expansion | First obtain permitted samples per venue and provider plus dated identity, matched index, eligibility and tariffs. Compare long-only, short-only and mixed runs with direction applied before allocation. Mark assumed eligibility, publication-only history and unverified fees separately. A four-trade development result cannot qualify the strategy. |
| FX P2 | First frozen replication candidate. [Archived results](../../research/hw-strategies/ny-reversal.md) have only 25 MetaQuotes and 22 Exness closes. Keep feed, pair, direction and overlap separate. Mark 18 December 2021 through 17 December 2026 and all other examined windows as discovery. Verify additional dates are actually unseen before sealing them. Otherwise collect prospective observations after registration. |
| Other FX | Preserve P3 and P7 for sensitivity checks. Intrabar and M5 reversal, London v7 and failed challengers remain historical controls. Keep 1,646 saved records in 50 groups with 19 unresolved. Never pool feeds or count unknowns as wins or losses. Local A–F and the rejected watcher have independent policies and cannot serve as P2 holdouts. |
| Model and verifier scope | The six Qlib test predictions did not establish an advantage. Retain Qlib and LightGBM offline. Keep the existing NautilusTrader and LEAN supplied-order checks. Add raw-input implementations with no access to native answers until comparison. Use TradingAgents-style evidence and Freqtrade-style look-ahead checks within existing services. Keep local MCP research-only. Defer Hummingbot, Alpaca brokerage and any new bot runtime. |

**Reference IDs for BASE** (public artifacts only)

| Artifact | Identifier |
|---|---|
| Public source | `c95d7f187c2a317ca6a2287148cf10c50a80e928` |
| Study | `ece8880f33385ccf460d2ee4f2df247c3e1e02289f12e898b3ae83b7978c264d` |
| Feature digest | `15672120229cc752ef4ac7e9d9b054b3280369c942d725a932c1dc4b8dc3308a` |
| Supplied-order comparison | `a3857c15a4457c109e85ba3edec7b383066fd78d572442838d89ae8a9979d30d` |
| FX ledger with normalized newlines | `9d5d182e249a3c67ba22c4bd5dcaf27855806cb20c6b9d507a20db72b3d53d7d` |

### Registration and decision rule

1. TRIAL freezes a protocol per family **before** outcome access. Record strategy and data hashes, timing rules, universe, allowed sides, risk and capital policy, execution and fee versions, baselines, minimum independent blocks, maximum drawdown, stress grid, trial budget, statistical threshold, drift threshold, persistence, cooldown and reviewer. Unset values block evaluation for promotion. Choose family-specific thresholds from development data and risk policy. Do not import another strategy's thresholds.
2. Group simultaneous symbols by session. Partition chronologically, fit preprocessing on training observations only, purge any label ending at or after test start, apply the declared embargo and reserve one sealed later period. Record failed, discarded and successful trials. No interim peeking or tuning after reveal. A changed rule needs a new version and fresh evaluation.
3. Evaluate the same opportunity set under the same budget. Report coverage, exclusions, unknowns, gross and net by side, fees by component, spread, slippage, turnover, exposure, payoff, expectancy, drawdown on closed and marked equity, and paired deltas with block uncertainty. Include delayed fills, higher costs, removal of the best trade, start shift, omitted symbols and missing-data scenarios.
4. A **paper review candidate** needs positive net expectancy on untouched observations and under registered stress, sufficient independent support, acceptable marked drawdown, a defensible baseline advantage and reconciled evidence. A tie, unpriced material exposure or inadequate sample keeps the incumbent or NO TRADE. A reviewer must independently decide on monitored paper use. No automatic deployment follows.

## Verification and release runbook

### During development

Run `devkit stages docs/implementation/research-portfolio/stages.json` from the repository root. The board is a starting snapshot, not a test runner. BASE is the first ready task. Record pass evidence before advancing statuses. Keep a failure blocked until its cause and a regression check are documented. The coordinator checks path overlap and limits dispatch even if several cards are ready.

Use the commands in [the assignment sheets](ASSIGNMENTS.md) from a disposable checkout on the current integrated commit. Commands assume Bash or PowerShell 7, the project Python 3.13 environment, Node 24 and locked frontend dependencies. Use Python 3.12 and .NET 10 only for optional workers as in [the public workflow](../../../.github/workflows/research-lab.yml). Use a private temporary profile per run and unique Playwright ports for concurrent checks. Keep licensed data off public runners.

```bash
# Linux, prepared isolated checkout
export TRADEFORGE_STORAGE="$(mktemp -d)"
export TRADEFORGE_DATA_DIR="$TRADEFORGE_STORAGE/research"
export TRADEFORGE_E2E_PYTHON="$(command -v python)"
export TRADEFORGE_E2E_API_PORT=28012 TRADEFORGE_E2E_UI_PORT=24192
python -m pytest -q research_backend/tests/test_research_lab.py research_backend/tests/test_agent_participation.py
python -m scripts.build_method_index --check
npm --prefix frontend run e2e -- pane-controls.spec.ts --workers=1 --retries=0
```

After each UI or lesson integration, the coordinator runs `python -m scripts.build_method_index` in the integration branch, inspects the generated diff and runs `--check`. Changes to shared schemas, query adapters, generated artifacts or CI are serialized. A worker's passing tests do not replace post-integration checks.

### Release evidence

| Gate | Required evidence and stop condition |
|---|---|
| G1 · evidence | Reproduce v1 and all classifications. Demonstrate an absent session and an unchanged morning decision. Review source permissions, byte limits, rollback and any PostgreSQL migration. |
| G2 · simulation | Compare balance, open risk, attempts, fees, event sequence and chart markers after partial fills, concurrency, expiry and restart. Require zero unexplained differences, duplicate fills, over-reservations or lock bypasses. |
| G3 · operator | Compare raw decisions before fills, retain all discrepancies, prove direction filtering and zero writes from assistant previews. Verify opt-in ownership, stale data, failure recovery and separate delivery status. Record model evidence as insufficient when appropriate. |
| G4 · learning | Verify no future leakage on the server, in the browser or during recovery. Confirm accessible exercises and correct abstention scoring. Verify generated links, lesson inventory and the exact chart cutoff. |
| Every integration PR | Run [all six Linux jobs](../../../.github/workflows/checks.yml) and the public replay on the same head. Manually dispatch public verification when path filters miss it. Require the pinned study, FX reconciliation, engine differences, current build, resume and browser evidence. Report skipped private checks separately. Reset evidence after changing the head. |
| Load and recovery | Dispatch [market-load](../../../.github/workflows/market-load.yml) with `all` on the release candidate. Retain dense recording, forward soak and process restart summaries and hashes. Verify a clean independent restore, PostgreSQL migration and offline rollback. Missing shards, timeouts or unapproved resource overruns fail this gate. |
| Unattended operation | Keep separate from the research release. The 45-minute load job cannot prove the [72-hour continuous qualification](../../CONTROLLED_QUALIFICATION.md). Use a suitable dedicated isolated host for that existing foreground test, only when commissioned. Require 72 uninterrupted hours, at least 140 recoveries and chart reconnects, unchanged code, `continuous_72h=true`, p95 under 2 s for decision batches and under 3 s for visible state and quote updates. Report sparse samples and memory growth. Short runs cannot be stitched together. |
| Provider-specific claims | Validate each authorized broker and sector source independently. Confirm exchange clocks, eligibility and fee provenance. Restore the original T10 archive only in an authorized isolated environment. Track genuine desktop delivery separately. No private input is required to test synthetic failure behavior. |

Each gate records the exact SHA, scope, owner, input and settings digests, command, assertion counts, first difference, failures, skips, environment, reviewer, redacted evidence location and rollback proof. Keep raw evidence private. Zero tests or silent fallback do not qualify a path. Before declaring capacity, pin the reference runner, queue, memory, disk and latency budgets. Fail on unexplained time reversals, missing or duplicated events or a broken receipt chain.

### Rollback and restart

1. The coordinator disables the affected v2 read or simulation path, pauses new admissions and affected schedules, and stops optional comparison or MCP workers. Preserve protective handling for existing simulated exposure.
2. Capture version, store bindings, last committed event, outstanding reservations, pending publications, settings and lease generations. Preserve the evidence chain and old receipts.
3. Revert only the affected integrated code to the last compatible SHA. If storage changed, use the tested reverse path or restore a separate compatible profile. Never remove PostgreSQL binding markers or overwrite the original archive.
4. Replay and reconcile both books and all independent file stores. Verify balances, lock states, disputed revisions, last cursors, delivery deduplication and unresolved positions. Restart one verified component at a time. Record the incident and rerun its regression before resuming admissions.

**Done for this planning phase** means the graph and assignments are ready to dispatch. No implementation, provider enrollment, scheduled job, new external integration, experiment, release or model activation is part of the planning change.
