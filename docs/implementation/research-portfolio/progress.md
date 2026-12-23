# First implementation checkpoint

This is the historical first checkpoint. See the [second checkpoint](checkpoint-2.md) for current development status and remaining G1 checks.

[Plan](README.md) · [Assignments](ASSIGNMENTS.md) · [Dependency graph](stages.json) · [Lab semantics](../../research/CASH_LAB.md)

**Local development only.** Started at `a696f47` in the isolated `codex/research-v2` worktree. The first commit `776bbe9` pins the plan, contracts, independent examples and baseline. No new database tables, live credentials, order routes or ledger writes. G1 and all release gates remain open.

## Try the research path

1. Open Data Center in the isolated development app and find **Cash session coverage**. Pick NSE or BSE, a matching provider, symbols and a short date range. Each run writes a local research receipt. Use a test profile.
2. Choose **Received by open** for strict issuer evidence. **Published by open** is a retrospective view. Inspect expected versus observed minutes, unavailable listings, closures, disputes and unknown calendars. A saved receipt reopens by venue and digest through the API.
3. Use **Review windows** on a complete or partial row. Check the close time, direction and reason. A gap only invalidates the affected 30-minute price window. Headlines use the received-by-open filter independently of issuer mode. This is a historical price and volume screen. It cannot establish quote arrival, permission to trade, fills or returns.

## Completed development packages

| ID | Scope and evidence |
|---|---|
| BASE | [Isolated baseline](baseline.md), local inputs separated, recovery inventory and synthetic baseline file, receipt and strategy checks. A production restore remains outstanding. |
| SPEC | Versioned records, generated JSON schema, clock validation, authority limits, separate outcomes and existing v1 tests. |
| REF | Gemini supplied independent synthetic examples. Codex checked paise arithmetic and corrected the one-minute distinction between opening labels and close fills. Reference tests pass. Public study reproduction remains at G1. |
| COST | A parallel Codex worker implemented dated, side-specific order pricing, cumulative partial-fill fee increments, slippage and explicit undated estimates. Cost and portfolio tests pass. No statement verification or ledger integration. |
| FX | [Deferral recorded](fx-review.md). Base Live AI and paper runtime checks pass. The separate local changes were excluded from these checks. |

## Partially implemented work

These cards stay open in the graph. The independently testable parts were integrated early using the synthetic contract.

- **DATA and FEED** handle requested symbols against scheduled days, dated issuer evidence, calendar revisions, split sessions and provider-scoped gaps. A request is limited to 500 symbol-days and 1,000 revisions. Complete the listing lifecycle, raw versus adjusted lineage, five prior sessions and sector joins.
- **FACT** handles separate issuer and macro headline counts, deduplication, and a regression case with over 512 unrelated events. Complete filing revisions, ratio suitability and peer comparisons. Headline groups are queried at review time and are separate from the saved price receipt.
- **COVER and G1** include Gemini's component and tests adapted to the local API, receipt storage, Data Center controls and browser coverage. Finish provenance for the expanded feeds, workflow triggers, cross-store plans, independent review and the v1 comparison.
- **TIME** includes prefix checks for the Indian cash price screen. A later gap or correction leaves earlier windows unchanged. The immutable feature cache work in SNAP, incremental parity across strategies and the specialist behavior in DESK are still required.

## Verification

Each invocation had an eight-minute hard stop. The combined Python run passed 201 tests in 78.63 seconds, with one Starlette test-client deprecation warning. The selection covered the new modules, v1 lab, company history, archive coverage, equity research, portfolio, participation, Live AI, paper runtime, PostgreSQL adapter and three baseline suites. The adapter checks do not exercise the new queries on a PostgreSQL server.

Frontend checks passed for TypeScript, six Journal control tests, 109 Vitest tests including both TSX cases, production build and three Playwright tests in the Data Center and research coverage specs. The Journal method index was regenerated and checked. Use the [assignment checks](ASSIGNMENTS.md) in an isolated profile with the same timeout. No CI dispatch, soak, provider download, production restore or promotion.

## Next parallel assignments

1. Codex owns the rest of DATA, including ticker reuse and suspensions. In the other slot, independently review COST and the synthetic references without changing the shared schema.
2. Once DATA passes, dispatch FEED and FACT in separate worktrees. After both pass, Codex handles SNAP while Gemini checks COVER against sanitized examples of the final contract.
3. Run TIME and DESK after SNAP, then collect G1 evidence before beginning SIM or TRIAL. Keep the original checkout separate throughout. To roll back this preview, use the original checkout and discard only the isolated test profile when no longer needed.
