# Local PostgreSQL operations

The migrated Windows profile uses PostgreSQL 16 in the dedicated TradeForge WSL 2 distribution. The Windows API, MT5 and provider integrations stay on Windows. Linux holds the cluster on its own filesystem. The WSL virtual disk lives under `D:\WSL\TradeForge`. The database listens on loopback port 55432. The `TradeForge PostgreSQL` Windows task keeps the distribution awake during an interactive session. Systemd starts the cluster. The API also checks readiness, authenticates and verifies the database identity and schema version at startup.

## Scope

* `research`, `catalog` and `cache` are the authoritative stores. Every imported table has an ordered typed SHA-256 and count in `control.stores`. These receipts describe the migration checkpoint. New writes can legitimately change the totals.
* `control.tick_files` indexes the original Parquet files and selected manifests by relative path, length and digest. The actual files, forward receipts, registrations, paper ledgers, calendars and broker exports stay in their original locations. Back these up separately.
* `legacy` contains compressed historical SQLite files and journals with their paths and hashes. Only the migration role has access. Old review fixtures, backups and the inactive practice profile are isolated from the active ledger. Their original files remain intact.
* The API writes through PostgreSQL. It uses a temporary in-memory SQLite evaluator for legacy read expressions such as custom clocks and JSON projections. Those queries load their referenced tables from a PostgreSQL transaction. Very large tables can use extra memory and time. SQLite remains the format for portable backups, isolated test profiles and frozen archives.
* This is a Windows profile binding. In the same Python interpreter, `tradeforge.postgres.vault()` locates the connection settings and `active.json`. Three password files use Windows current-user DPAPI. The app role cannot create tables or change the migration receipts. The reader role has SELECT privileges. The migration role owns the database.
* Keep the checkout on PostgreSQL-aware code. At the original SQLite paths, small markers prevent older binaries from using stale databases. Never remove the binding or markers as a way to recover from an outage. Local read-only originals have the suffix `.pre-postgres-<id>`.

## Storage decision for the isolated paper rehearsal

Keep PostgreSQL authoritative for the migrated research, catalog and cache stores. The research adapter now executes the exact archive progress, lab job status and trade count aggregates on PostgreSQL. It preserves ordering and parameter restrictions. Unsupported shapes keep their previous read path. For targeted diagnostics, `tradeforge.pg_profile.profile_reads()` records a bounded list of query families, routes, durations, projection sizes and exception classes. It omits SQL text, parameters and exception messages.

On disposable PostgreSQL 16 tables, two warmups followed by 100 measurements per variant produced matching outputs. Treat these as local measurements of three queries. They do not predict full API latency.

| Query | Previous median / p95 in ms | Native median / p95 in ms |
|---|---:|---:|
| Archive progress | 34.806 / 39.040 | 1.095 / 1.438 |
| Lab job status | 2.189 / 2.641 | 0.272 / 0.309 |
| Trade counts | 3.914 / 4.987 | 0.281 / 0.315 |

**Decision recorded 31 December 2026 by the implementation coordinator following independent operational review.** Retain SQLite for the [synthetic controller](implementation/paper-runner/README.md). Its writer is confined to one disposable profile. A pulse and the matching books commit together. An independent witness lets recovery detect an interrupted publication. Moving this writer to a service would add a database availability dependency and require a new ownership and recovery protocol. The synthetic controller has no operating feed, account or order authority.

The rehearsal rejected a second launcher, settled each synthetic book once and preserved the checkpoint, decision identities and stop intent through a consistent restore. Lock and owner-loss tests cover bounded retries and expired authority. An unavailable file, storage exhaustion or a prolonged lock can still interrupt recording. Never infer current authority from restored health or start a competing writer.

For recovery, wait for a confirmed stop, both books flat and every writer released. Fence launchers, back up both databases consistently and preserve the complete runtime metadata and stop markers at the same checkpoint. Verify integrity, the entire event sequence, timestamps, digests, witness, epoch, origin, pending exposure, losses and fees. A tested restore uses the original profile identity and path. Preserve the original evidence separately. A missing or conflicting witness requires reconciliation. Follow the controller runbook for the single verifiable lag case.

This decision covers the isolated fixture only. A shared operating binding would require a common writer fence, a verified outage and contention rehearsal, a separate storage decision and an approved transition. There is no migration or fallback writer for the operating campaign in this change.

## Normal checks

Use PowerShell at the project root, signed in as the migration user.

```powershell
$py = '.\.venv\Scripts\python.exe'
Get-ScheduledTask -TaskName 'TradeForge PostgreSQL','TradeForge Midnight Research'
wsl.exe -d TradeForge -u postgres --exec pg_isready -p 55432 -d tradeforge
& $py -c "from tradeforge.postgres import wake; wake()"
Invoke-RestMethod 'http://127.0.0.1:8000/research/api/operations/health'
Invoke-RestMethod -Method Post 'http://127.0.0.1:8000/research/api/operations/integrity'
```

The integrity check reconstructs the two stores in temporary files, then runs SQLite integrity and foreign-key checks. The lab's lighter check verifies PostgreSQL index readiness and validated key constraints. If a database connection fails, pause jobs, check WSL and inspect the service before retrying. No automatic writer failover is provided.

## Backups and recovery

Use the [offline baseline procedure](BASELINE_RECOVERY.md) to compare independent restores, verify strategy decisions and capture supplementary archived files.

Use a restricted, independent backup directory. Allow space for the data, dump and restore. Run the database drill outside peak hours. It creates a fresh database and prints its name.

```powershell
$backup = 'K:\TradeForge-PG-Recovery'
& $py -m scripts.forex_backup create storage $backup
& $py -m scripts.postgres_admin drill --folder $backup
```

The first command exports both application stores from one repeatable-read snapshot, copies the associated market files and verifies references and checksums. Its output is a portable SQLite-format profile that contains sensitive local data. The second saves a custom-format dump including the cache and legacy archive, cluster roles and profile files in separate DPAPI-protected artifacts and restores the dump into an isolated database. DPAPI recovery depends on the original Windows user and key material. A local copy alone does not cover loss of the machine. Keep an independently encrypted copy of the portable backup, raw archives and necessary recovery keys on a separate device.

For a restore test run `scripts.forex_backup verify` on the backup directory, then `scripts.forex_backup restore` with that directory and a new, empty destination path that does not yet exist. For a PostgreSQL drill use `scripts.verify_postgres` only with a disposable `restore_<id>` database granted CONNECT to the application and reader roles. Never run mutation tests against the active database. Only a cluster administrator should restore roles. The database dump alone omits the roles.

## Cutover and rollback boundaries

The original migration used `scripts.postgres_admin provision`, followed by `scripts.postgres_migrate` on a verified restored profile and separate consistent cache snapshot. `scripts.postgres_archive` preserved old fixtures separately. `scripts.postgres_cutover` compared the live stores under writer locks, accepted a refresh of the derived cache, and required the catalog and research data to match exactly. Activation requires `--activate`, a stopped API and schedule, and filesystem support for hard links on each source volume. The cache snapshot is stored alongside the sealed portable backup. Migration checks the current research schema and includes the publication registry even when no dataset has been published yet. These are one-time steps. Do not repeat them against a running installation.

During cutover, `active.pending` blocks profile access while the source files are being preserved. The final binding is published after all markers are in place. A failed replacement rolls the source files back. If the process stops abruptly and leaves a pending file, keep writers stopped, preserve that file, and verify the state of each original and marker against the sealed backup before recovery.

After activation, prefer repair or recovery into a new PostgreSQL database. For a portable rollback, pause the collector, API and any writers. Capture a fresh verified portable backup and a PostgreSQL dump. Restore into an unused directory. Reconcile all new journal entries, immutable records, sequences, balances, reservations and market files. Preserve the raw broker and paper evidence separately. Keep the old profile stopped while verifying the restored one with trading disabled. Never promote the original SQLite files after PostgreSQL has accepted writes. If PostgreSQL is down, recover it and reconcile the last committed events first.

Schema changes require a reviewed PostgreSQL migration and matching export metadata. The API does not apply SQLite schema upgrades to a migrated database. Keep private connection files, archives and backup data outside Git.

Existing PostgreSQL stores continue to keep the original review and ignore equivalent duplicates until the submission history migration. With writers stopped and a verified backup, run `python -m scripts.upgrade_review_submissions` under the migration role. The transaction updates the research store and its SQLite export metadata together. Fresh migrations already include the table. Older review originals remain available at the original download endpoint. Submission history begins with uploads accepted after the upgrade.
