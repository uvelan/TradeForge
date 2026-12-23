# Release decision · HOLD

**Local development candidate** `6bcb822b5b8ddf4ada4f5b3e8ee04118f9676683` on `codex/research-v2`. This record follows the code commit. Reviewed on 23 December 2026. The integration coordinator owns local rollback. Independent Codex review was scoped to G1, paper-book accounting, tape commitments, panel selection and automation recovery. It did not authorize a production release. Gemini contributed the initial comparison and practice components. No workflow was dispatched, no remote branch was published and no schedule, model or order access was activated.

**Allowed scope** is local historical analysis and synthetic paper simulation using a separate profile. The [G1 evidence](g1.md), [G2–G4 checks](integration.md), [operator guide](../../research/CASH_RESEARCH_V2.md) and [restore recipe](../../research/CASH_RECOVERY.md) describe the inputs, measured results and limitations. Checks ran on Windows with Python 3.13, separate Python 3.12 workers, .NET 10 and disposable PostgreSQL 16 under WSL. Each local process tree had a maximum of 480 seconds. Test groups overlap.

## Recovery and load

| Local workload | Observed evidence |
|---|---|
| Rolling recovery | Four symbols and 144 events. Bounded shards matched a single replay through duplicate overlap, interrupted ownership, stale peers, transport loss, low space and abrupt process exit. |
| Dense recording | 18 passed in 14.57 s, including independent 30 s and 61 s recovery oracles. |
| Forward session | One simulated full session with overlap, restart and exit passed in 35.30 s. |
| Market integrity | 122 market release and India paper regressions passed in 67.81 s. |
| Process restart | 39,692 ticks, 122 late, 42 checks before and 42 after restart. Export and frame digests matched. |
| Backups and restore | 32 checks in 29.93 s covering malformed manifests, missing or changed files, interrupted import, fresh restore and rollback. Verified reservations, unpriced inventory, balance and duplicate receipt handling in isolated fixtures. |

The restart export digest was `4f02765c4b2a5421ef72a82079df2f17678913d5171ffb95f2f64ac30113283e`. The frame digest was `eafa61db59b6610800924a4428d04238086ee33d4d1ff7c6262dd99eadeee33d`. The P2 register source digest was `e02659cf9197773932a11679b354daa385a358297a8cd757e4a89ee61bc1a5a9` and the FX ledger digest was `9d5d182e249a3c67ba22c4bd5dcaf27855806cb20c6b9d507a20db72b3d53d7d`.

The PostgreSQL 16 role and SQLite agreed on the expired intent `05d4b8112375efdd0207d4af3c9196300ba6082e21cfb5772308d2ba6b80d1d3` with no delivery. The rehearsal uses the normal importer's read access to schema metadata. Removing that from the disposable harness initially prevented catalog reads. Both G1 checksums matched again after the harness correction.

## Remaining gates

The four [market-load](../../../.github/workflows/market-load.yml) workloads ran independently on local development code. The workflow now limits each command to 480 seconds with a ten-second forced termination grace period. Its outer 45-minute job includes setup and all four independent workloads. The hosted run requires a published revision. It was not dispatched. No hosted run links, reference-runner resource proof or same-revision Linux sign-off are available. The load and release gates remain open. A separate 72-hour unattended qualification is outside the time limit. The short simulated sessions cannot establish continuous uptime.

Prospective FX evidence, provider entitlements, executable quotes, actual desktop delivery and production-scale restore are unverified. The negative February sample and sparse comparison folds do not support promotion. Private FX work on the original checkout remains separate.

## Rollback

Keep admissions and optional schedules disabled. Stop the optional workers and preserve paper obligations. Retain immutable receipts, locks and all original archives. Use a separate checkout and compatible storage copy at `8a57262` for the preceding G1 implementation. Reconcile both stores, open positions and delivery IDs before resuming. Never replace the original profile or remove a database binding. The local restore tests exercised separate targets and the original simulated SQLite profile remained readable.
