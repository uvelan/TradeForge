# Shared paper capital and reservations

Lesson `paper.reservations.v1` · All examples use simulated orders. The internal [ledger](../research_backend/app/paper_ledger.py) owns a separate paper pool. The historical terminal, connected desk and real accounts retain their balances. No HTTP order endpoint or broker connection exists in this module.

## Reading a receipt

A **reservation** sets aside capacity before an entry. A **fill** records an actual simulated execution. A **position episode** begins at the first entry fill and ends when the last unit is sold or bought back. An approved proposal alone cannot produce a profit.

Each result includes its revision, receipt digest, lesson and order authority. A failure such as `CAPITAL_LIMIT` includes a reason. Replaying the identical command returns its original receipt. A changed request needs its own command ID. An attempted fill has a separate unique ID, including when rejected. Quote evidence, conversion rates, estimated costs and execution events must come from an independent simulation adapter.

| Status or reason | What happened | What to check |
|---|---|---|
| CREATED, RESERVED | The pool or the proposed hold was recorded. | Compare available cash, capital held and the loss budget. |
| CAPITAL_LIMIT, POSITION_LIMIT, INSTRUMENT_BUSY | There is insufficient cash or capacity, or the instrument already has an active order or position. | Inspect pending and open units together. |
| AFTER_COST_RR, RISK_INCREASE | The execution no longer satisfies the reward requirement, or it exceeds the reserved loss. | Recalculate at the executable side with allocated fees. Check each slice and the total. |
| ORDER_RISK_LIMIT, RISK_LIMIT, DAILY_LOSS_LIMIT, DRAWDOWN_LIMIT | The projected loss exceeds at least one budget. | Include remaining stop risk, booked losses, start-of-day cash and peak cash. |
| UNKNOWN_* or a concentration limit | A required mapping or cap is missing, or aggregate exposure is too large. | Check the pinned symbol, currency legs, issuer, sector and correlation group across instruments. |
| STALE, OUTSIDE_SESSION, INVALID_BOOK, AMBIGUOUS_BOOK, MAPPING_CHANGED | A quote is too old, outside the session, inconsistent or from another binding. | Obtain a verified observation. An invalid exit leaves the position open. |
| OPEN, REDUCED, CLOSED | An entry added units, an exit left units, or the final exit completed the episode. | Inspect the native net amount and remaining quantity. A reduction cancels any unfilled entry remainder. |
| CANCELLED, EXPIRED | Unfilled capacity was released. | Inspect any filled units separately. Expiry requires an explicit command and late entries are rejected. |
| UNPRICED, UNSETTLED_BALANCE, SETTLED | An open position lacks a usable valuation, a reduction has an unresolved currency posting, or converted proceeds have been posted. | Preserve the exposure. Restore valid evidence before increasing risk. |

## Try the capital decision

Two simulated buys each request 1,000 units at an ask of 1.00000 with a bid of 0.99999. The USD pool has $1,500, leverage is 1 and the charge is $0.10 per side. Assume zero additional slippage, a stop of 0.99000 and a target of 1.02000. Can both requests proceed? Would a 2.00 minimum reward per unit of risk pass?

<details>
<summary>Reveal the calculation</summary>

- One position needs $1,000 principal, $0.01 opening spread impact and $0.10 entry charge. The hold is $1,000.11. The spread impact protects available margin. It is never posted as another fee.
- The gross target distance pays $20 for $10 of downside. The planned reward divided by risk is 2.00.
- The net target pays $19.80 for $10.20 of downside. The effective ratio is about 1.9412. The recorded ratio truncates to 19,411 basis points. The threshold check uses integer cross multiplication before truncation.
- At a 2.00 requirement both proposals fail. At 1.00 the first accepted reservation leaves $499.89 of capacity. The second is rejected. Cash remains $1,500 until there is a posting.

</details>

## Precision and recovery

The [budget rules](../research_backend/app/paper_budget.py) use integer ticks and whole quantity steps. FX quantities must also be multiples of 1,000. A long uses the ask plus slippage to enter and the bid less slippage to exit. A short does the reverse. Stop and target levels refer to the closing side. Estimated charges protect capacity while actual charges are posted once per fill. Partial exits consume the oldest entry lots first. Crossing through zero is unsupported.

The account currency is USD or INR. Monetary amounts use cents or paise. Rate evidence declares INR per USD as a positive fraction. Each converted debit rounds up in magnitude and each credit rounds down. At ₹83 per dollar, charging one paisa twice requires two separate one-cent debits. A single two-paise charge costs one cent. A split entry that would exceed the initial loss budget is rejected. Fresh quotes and rates must be at most ten seconds old. Missing conversion evidence on a protective exit leaves its native result pending. A subsequent settlement converts each outstanding posting individually.

Use `snapshot(portfolio)` to inspect balances and `audit(portfolio)` for the same verified replay. Both read the event chain and check each outcome, state digest and final head. A retry cannot repair a conflicting command or corrupted chain. Stop the writer, preserve the evidence and compare with an isolated restore. To roll back, disable this adapter and retain its events and head together. No legacy account needs conversion.

This first ledger uses market orders, one net position per instrument and at most four simultaneous holds per pool. The cash loss baseline rolls on a UTC day change only when flat. It does not implement venue-specific daily win locks, authoritative feed binding or overnight carry. Unpriced positions can require manual reconciliation in an isolated simulation. Full replay on each command still needs throughput qualification.

Reproduce the cases in [shared pool tests](../tests/test_shared_paper_pool.py) and the disposable PostgreSQL contention exercise in [migration verification](../scripts/verify_postgres_migration.py).
