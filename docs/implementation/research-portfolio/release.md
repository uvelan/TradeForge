# Release decision · approved for research and simulation

[PR #125](https://github.com/uvelan/TradeForge/pull/125) · Code revision `45f3c484e2edfc558b1a881e9286c038fdc14705` · 23 December 2026

The coordinator and an independent Codex reviewer cleared the code for historical analysis and isolated paper simulation. This decision covers the source merge only. No deployment, live execution, production restore, provider enrollment, model promotion or unattended operation is approved. The merge requires green checks on the final documentation revision as well. The linked PR records that revision separately.

## Hosted gates

- [Linux checks](https://github.com/uvelan/TradeForge/actions/runs/51332320279) passed all 17 jobs. All 4,218 collected backend cases were accounted for with 4,216 passed and two skipped. The eight browser groups passed 406 cases, recording and replay passed 89, and all three saved-session journeys passed. The build ran 118 frontend unit tests. Two additional MCP transport tests passed in the isolated research environment. The build, startup and shutdown, restore, restart, recording, browser journeys and PG16 migration passed. Only two named private T10 cases lacked their original archive.
- [Public research](https://github.com/uvelan/TradeForge/actions/runs/51332320260) matched the pinned [G1](g1.md) study, including 14 trades and −5,410 paise net, or −6,579 with double slippage. Both engines matched 28 scheduled fills. All ten raw cases across 18 windows matched. FX reconciliation covered 1,646 records in 50 groups.
- [Market-load](https://github.com/uvelan/TradeForge/actions/runs/51332313015) ran all four workloads on the same head. Dense recording passed 18 cases, forward simulation passed one, and market integrity passed 122. The restart replay recorded 39,692 ticks including 122 late ticks. Its 42 checks and both hashes agreed before and after restart.

| Workload | Elapsed | Peak RSS in KiB |
|---|---:|---:|
| Dense recording | 12.81 s | 230,244 |
| Forward simulation | 18.83 s | 156,032 |
| Market integrity | 22.45 s | 205,080 |
| Process restart | 11.06 s | 303,624 |

Verified the [artifact](https://github.com/uvelan/TradeForge/actions/runs/51332313015/artifacts/17661839955) revision, all four exit statuses and ZIP SHA-256 `e4109c71f1c275312574711effaa46fdc26e4ceb2efe78706897fe4851af8471`. The restart export digest was `4f8eeb7752ee13f3e48a19f4f0e926dddde9f7925730c3c4765f3b57f11d47f6`. The frame digest was `2861b02251e02133e95807ff0da0dabafe56e2e36a5aa81eab333931c0a87a20`.

[Integration evidence](integration.md) records the local checks. [Recovery instructions](../../research/CASH_RECOVERY.md) cover interrupted imports, clean target restore, duplicate receipts, unpriced positions and rollback. The release workflow keeps each individual test invocation below ten minutes. The backend collector checks assignment against the frozen collection and detects unexpected skips or missing outcomes. Browser retries are disabled.

## Findings resolved

An initial [Linux run](https://github.com/uvelan/TradeForge/actions/runs/51330716530) exposed a genuine priority race, a disconnected startup probe and an invalid future-day fixture. Processing completions before reusing capacity preserves priority. The startup probe tolerates a transient reset for at most 30 seconds before browser assertions begin. The fixture now proves tomorrow's claim is rejected before advancing the clock and testing a changed holiday calendar. The independent reviewer checked the fixes on the code revision above.

## Boundaries and rollback

The forward session ran on simulated time. No continuous 72-hour qualification was attempted. No real brokerage data access, desktop delivery, prospective FX validation, production-scale recovery or market capacity claim follows from these tests. The public sample is negative and the model folds are sparse. The movement filter remains unchanged.

Keep existing protection active and pause new admissions, schedules and optional workers before rollback. The integration coordinator owns local rollback. Preserve immutable evidence, open positions, reservations and alerts. Use a separate compatible copy of the profile at `8a57262` and verify all books and delivery IDs before resuming. Do not reuse a v2-configured schedule with older incompatible code. The original working checkout and its private FX edits were excluded.
