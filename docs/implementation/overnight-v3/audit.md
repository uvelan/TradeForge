# Implementation review

## Scope and decisions

Antigravity reviewed the design first and produced the independent policy, reporting, supervision, discovery and export work. Codex integrated the changes in a separate checkout. Antigravity and an independent Codex reviewer examined failure cases before the final end-to-end gate. The coordinator also checked pause and daily close while running regression.

| Finding | Correction and evidence |
|---|---|
| A new comparison could overwrite the six-book experiment or attach to a different day. | Separate root, schema, writer locks and strict book order. The recorder-to-report test retains a legacy sentinel and verifies the source desk revision, quantities and attempts. |
| A later close might be used at an earlier quote timestamp. | Link the final fill to its CLOSED receipt and use that action's timestamp. Require unique settled examples and purge any label unavailable at the split. Exercise malformed inputs and future rows in model, discovery and export tests. |
| A corrupted reservation could appear consistent by count. | Re-execute each native effect, compare resulting receipts and ledger, and match each active identity, reservation and target. Bind setup evidence, side and timing before accepting a normal restart. |
| Veto decisions could accept malformed or late replies, or reuse the quote at approval time. | Validate context, reviewer fields and window. G–L require a later quote. Keep A–F timing compatible with the established experiment. |
| Research corruption could block protective exits. | Protect only with a valid underlying paper ledger and slot mapping. Drain on pin damage. Suppress invalid review details in the protective projection and withhold final reporting until reconciled. Never fabricate a price. |
| A user stop, rebind or intervening registry could race automatic renewal. | Make renewal opt-in. Serialize against the worker and recheck the desk, day, root and daily stops, eligibility and exact four instrument declarations inside the registry write transaction. Inspect again before spawning. |
| A paused desk suppresses the demo probe. The supervisor could interpret this as terminal loss. | Only a running desk requires a positive probe. Follow a pause or resume revision only when it directly extends the pinned receipt chain with the same profile and plan. |
| The daily close creates a dated stop which could end continuous supervision. | Respect the dated stop through that session and wait for a new day. A root stop remains persistent. A simulated two-day test observes pause, resume, drain, publication, next-day launch and manual stop. |

## Residual limits

The simulated test supplies deterministic reviewer responses and controlled quotes. It does not certify a desktop's availability, real MT5 connection, model quality, handling of every market interruption or pricing fidelity. A corrupted native ledger or unpriceable exposure requires manual reconciliation. The export manifest declares that no external engine ran. The UI accepts a validated, read-only projection. It cannot authorize execution.

See [operations and rollback](../../OVERNIGHT.md) and [verification evidence](verification.md).
