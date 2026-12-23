# Second implementation checkpoint

[Plan](README.md) · [Dependency graph](stages.json) · [First checkpoint](progress.md) · [How to inspect a review](../../research/CASH_LAB.md)

**Development evidence only.** Base `ed31865` on the isolated `codex/research-v2` branch. No production data, live provider requests, order writes or shared branch updates. Release review is outstanding.

## Development checks

| Card | Delivered and checked |
|---|---|
| DATA | Full-day suspensions, ending reasons, corrections and ticker reuse use the dated issuer history. Split and bonus series have distinct raw and adjusted digests. The suspension test failed as expected when the exclusion was disabled in memory. |
| FEED | The new `research_feed.py` diagnostic uses provider-specific calendar, listing, session and sector references. Tests in `test_research_prefix.py` cover missing fifth sessions, holidays, special opens, calendar revisions, disputes, stale index membership, venue separation and unsupported providers. |
| FACT | Codex implemented as-of filings, comparable peer checks, ratio availability, adverse effects and pre-release expectation sources. The regression caught removal of the receipt cutoff. Optional peer input is bounded to twelve explicit issuers. The Data Center does not guess peer issuers. |
| COVER | Gemini supplied a synthetic prior-session component and tests. Corrected reverse-date labeling, adapted source details and verified the fifth slot. Mobile checks exercise a real missing date. The partial-session browser example uses mocked responses and backend tests exercise the live application routes against synthetic data. |
| SNAP | Published trade windows use a 512-entry exact cache. Recorded quotes use the existing pinned stream cache and never imply traded volume. Saved reviews keep source references alongside feature results. A separate Gemini example yields 50 / 18 = 2.77778 for median-volume comparison and 100 / 80 = 1.25 intraday. Tests cover warmup, rewind, revision, eviction and unchanged unaffected windows. |
| TIME | Whole and partitioned Indian cash replay agree with reversed task submission, including a boundary one minute before eligibility. Unsupported receipt clocks are rejected. The suite covers delayed peer data, missing arrivals, strategy compatibility and the existing CRT, Midnight and strict SMT examples. This does not establish parity on private market exports. |
| DESK | A second Codex assignment produced deterministic structure, volume, company, issuer news, macro and risk findings with measured values and vetoes. Only evidence received by the financial snapshot can inform it. Tests include adverse cash conversion, contradictions and untrusted instructions. A mutation ignoring the prior filing failed the expected check. |

## Local evidence

- 296 tests passed in 90.34 seconds across research, company history, feature and specialist suites, parity examples, portfolio, agent, baseline and PostgreSQL adapter checks.
- A separate 63 tests passed in 43.89 seconds for SMT integrity, causality and the evaluation pool. Another 16 passed in 5.32 seconds for strategy compatibility and paper baselines. A Starlette test-client deprecation warning remains.
- After adding the opt-in premarket schedule, 151 tests passed in 46.24 seconds. This run overlaps the earlier selection. It includes idempotency, discard on calendar closure, provider mismatch, immutable review readback and existing market-release checks. The schedule defaults to off. It was exercised in fixtures only.
- TypeScript, six Journal controls, 111 Vitest tests, the Vite production build and three Playwright browser tests passed. The regenerated index validates 3,047 public methods.
- Each test process was limited to 480 seconds. No public workflow was dispatched. Changes to its path filters cover shared research inputs, engines, tests, dependency locks and the affected UI.

## G1 integration

Choose **Daily research schedule → Previous session review** to opt into saved Upstox or venue-specific Kite minutes. The scheduled result lives only in the routine receipt. The interactive Data Center path saves its own snapshot with separate readback. Both use the same window builder. No operator schedule was enabled. The first implementation of the snapshot test submitted a request without a JSON content type. The API correctly rejected it and the test now covers both paths. The sector revision is loaded once per review, with only the prefix available by each cutoff entering the specialist evidence.

| Synthetic evidence | v1 full-session screen | v2 historical inspection |
|---|---|---|
| Sunday followed by an absent scheduled NSE day | Neither appears in the complete-session list | One excluded day and one missing day with 0 of 375 minutes |
| Missing minute at offset 45 on an otherwise complete synthetic day | Excluded from complete-session runs | The first 30-minute window remains available. The next records a gap. No fill is assumed. |
| Earlier receipt after a calendar correction | Existing study data stays unchanged | The new review digest changes while saved readback and unaffected price decisions remain stable |

## Remaining G1 evidence

The main remaining gate is integration qualification. A passing adapter suite is insufficient to establish query plans or migration behavior on a real PostgreSQL instance. Capture those results using a disposable instance with synthetic data. Keep the original bindings unchanged. The February 2021 public comparison and independent sign-off are also pending. The 72-hour load qualification is outside the current test limit.

Only begin SIM and TRIAL once G1 is qualified. Assign those cards to separate worktrees. Keep ledger changes behind the simulator gate and preserve the FX deferral. To roll back the preview, use the pre-checkpoint branch revision with an isolated profile. Added receipts have separate kinds and v1 does not consume them.
