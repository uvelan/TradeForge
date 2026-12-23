# Research recovery rehearsal

Run only on an isolated development machine. The fixture generates two synthetic instruments, fake quotes, a paper account, a holiday override and three supplemental files. No original application profile, provider, notification sender or saved credentials are needed.

## Checks

From the repository root, run each process with an eight-minute hard timeout including descendants. Use a fresh temporary storage directory and test profile. A timeout is incomplete.

```powershell
python -m pytest -q research_backend/tests/test_research_recovery.py research_backend/tests/test_qualification_sessions.py research_backend/tests/test_qualification_faults.py
python -m pytest -q tests/test_research_restore.py tests/test_postgres_adapter.py
```

The default restore run uses SQLite. To include the actual PostgreSQL test, set `$env:TF_DISPOSABLE_PG16='1'` for that test process. This requires the TradeForge WSL distribution, its postgres user and PostgreSQL 16 tools. The G1 helper starts a fresh loopback-only cluster under a temporary directory with a random port, user and credential. The test makes a PostgreSQL custom-format export of the migrated research database and restores it into a second, empty database in that cluster. It does not contact the normal service. No PostgreSQL credential is passed on the command line.

## Acceptance evidence

- The four-symbol stream has 144 unique observations, ten duplicates, an explicit reconnect gap and a lease change. Eleven-row read pages must concatenate to the original unsharded replay. Simulated low free space blocks admission. An injected write failure and an abrupt child process exit before commit leave the previous cursor, blocks and checkpoints intact.
- The sealed SQLite backup includes the synthetic operational ledger. Supplemental files carry a calendar, a tape and a model-version marker with a separate checksum manifest. Interrupted copying and a corrupt manifest must leave no published destination. Losing a required supplemental file fails verification.
- The SQL rehearsal feeds a truncated dump first and requires a failed restore with no partially published research schema. A complete single-transaction restore must reproduce the same paper history using the application role. The original SQLite fixture must reopen unchanged after both restore paths.
- The independent accounting audit reconciles five event revisions, one still-reserved order, one open unpriced position, one paid fee of ten USD cents and a remaining cash balance of 999,990 cents. Retrying the original fill and delivery acknowledgement leaves the event sequence and balance intact. A contradictory acknowledgement must fail.

## Limits

These are bounded synthetic rehearsals. The accelerated sessions do not establish uptime or continuous-load capacity. The standalone model marker and sample tape check file preservation only. Full model inference, cross-host restore, an operator snapshot, a distinct old-code rollback and 72-hour endurance remain unverified. Keep release gates open until the intended deployment scope has its own evidence.
