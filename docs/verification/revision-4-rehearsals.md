# Offline safety and study rehearsals

This change exercises existing paper controls in disposable tests. There are no startup hooks, external data clients, routes, schedulers, account migrations, operational allocations or automatic promotion paths. A rehearsal cannot authorize a session. Keep the cancelled evaluation stopped.

## FX lifecycle

Use `tests/v31/durability/test_lifecycle.py` as the end-to-end example. It drives the frozen portfolio simulator, presents its postings to the rehearsal under a scoped paper guard and reads back the existing recovery store on file and SQLite backends. Use a fresh temporary store. The v2 checkpoint is intentionally incompatible with stopped v1 recovery. Never point either version at the other's state.

The caller authenticates the registration including account, source, run, window digest and rollover, the native decision and listing, authoritative late dispositions, shutdown proof, grant source and clock. Rehearsal processing cannot establish those facts. Native rules still decide signals, retests, triggers and exit priority. Feed the held side independently of optional work. A confirmed cancellation consumes the attempt. A rejected cancellation keeps the reservation. A reduction needs the executable side and sufficient depth. A failed reduction leaves a due obligation. Fractional cash stays unsettled pending reconciliation. The first valid reduction after an interruption needs an observation later than the latest interruption. The guard checks the pinned inventory, clock, grants and quote together on the final read. Stops use the trusted clock. An unmatched late fill records a conflict and invalidates any flat certification without assuming an owner or changing inventory.

The checkpoint and source-event identity commit together under the existing writer lock. Read the current revision and inventory before binding a new guard. A handoff needs a fresh digest, last event and successor grants. The monotonic sample must come from the same trusted timebase after restart. Preserve absolute expiries. Clock uncertainty must prevent increases. A stop, conflict or unresolved balance cannot be cleared by reopening the checkpoint.

## India

`tests/v31/venues/test_india_protection.py` passes fabricated side-specific timestamps, prices and depth into the fixed one-share ledger on a copy. A recent trade cannot refresh an old bid. A due exit uses its own verified listing and session even if the ask or peers are absent. A simultaneous crossed quote leaves the exit unpriced. Entry screening requires the complete permitted control and the existing pending decision. The caller verifies the dated listing map and reevaluates cost and capacity at every check. A successful screen still confers no permission. Alternative venue comparisons are descriptive.

## Study controls

`tests/v31/qualification/test_rehearsal.py` uses fabricated paired observations. One shared registry reserves sealed sources before exposure. Register each variant before supplying rows. A rehearsal consumes public FX eligibility immediately. The result always stays on HOLD. All timing differences and economic inputs come from the supplied paired paths. An FX request change counts only on an eligible session with two known, different request times for the same safe, settled opportunity. An economic difference without such a timing difference blocks the comparison. Session resampling does not establish independent issuer evidence. India results cannot enter FX qualification.

The helpers replace manual checking of a synthetic stop sequence, paired controls and the executable side of a due obligation. They do not verify real data rights, generate strategy decisions, run a trading session or certify production readiness. Source verification, complete session evidence, issuer dependence, power and tail coverage remain separate gates for any future study.

## Verification and withdrawal

```text
python -m pytest tests/v31 research_backend/tests/test_india_paper.py research_backend/tests/test_india_paper_regressions.py
```

To withdraw the rehearsal, stop using the offline modules and revert the isolated change. Preserve any captured checkpoints and alerts. Never reset a stop, restore an older ledger over a newer one, or restart an evaluation for rollback.
