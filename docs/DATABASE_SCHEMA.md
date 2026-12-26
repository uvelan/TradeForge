# Database Schema

TradeForge maintains two logical application stores (catalog and research) plus optional local archive and cache structures.

## Fixed-point catalog store

- Migration `0001` creates `dataset_versions`, keyed by a SHA-256 digest of series identity and canonical content.
- Rows track coverage, row count, price scale, acquisition timestamp, Parquet file path and SHA-256 digest, schema version, and validation status, with a composite index on provider, feed, instrument, and timeframe.
- SQLite connections enforce foreign keys, WAL journal mode, `synchronous=FULL`, and a `5000 ms` busy timeout.

## Research store ([`research_backend/app/db.py`](../research_backend/app/db.py))

The research database uses UTC ISO 8601 (`Z`) timestamps and additive, append-only / immutable tables with SQLite `CHECK` constraints, `json_valid(...)` checks, and foreign-key integrity across domains:

- **Midnight & SMT evidence:** `midnight_learning_runs`, `midnight_quality_runs`, `midnight_quality_windows` (`WITHOUT ROWID`), `midnight_quality_decisions`, `midnight_observations`, `midnight_outcomes`, `midnight_operator_decisions`, `smt_event_history`, `smt_source_corrections`.
- **Tick recording & monitoring:** Immutable quote/tick recording sessions, window audits, archives, and signal-monitor rule/alert/review tables; see [LIVE_QUOTE_RECORDING.md](LIVE_QUOTE_RECORDING.md), [MARKET_DATA_ENGINE.md](MARKET_DATA_ENGINE.md), and [RECORDING_SIGNAL_MONITOR.md](RECORDING_SIGNAL_MONITOR.md).
- **Paper trading, review & coaching:** Forward/historical paper session ledgers, checkpoints, `forward_lessons`, `coach_attempts`, `broker_exercises`, and India cash paper/audit/cohort tables; see [PAPER_PORTFOLIOS.md](PAPER_PORTFOLIOS.md), [FORWARD_REVIEW.md](FORWARD_REVIEW.md), [PRACTICE_BUNDLE.md](PRACTICE_BUNDLE.md), and [INDIA_RELEASE.md](INDIA_RELEASE.md).
- **Operations & activity inbox:** Scheduled policy revisions, leases, event timeline, and outbox delivery tables; see [OPERATIONS.md](OPERATIONS.md), [SCHEDULE_OWNERSHIP.md](SCHEDULE_OWNERSHIP.md), and [ACTIVITY_INBOX.md](ACTIVITY_INBOX.md).

## Migrated PostgreSQL 16 layout

On migrated Windows profiles (see [postgresql.md](postgresql.md)):

- `research`, `catalog`, and `cache` hold authoritative application tables.
- `control.stores` and `control.tick_files` store migration receipts and Parquet/manifest digests.
- `legacy` retains compressed historical SQLite files and journals (accessible only to the migration role).
- Application writes go through PostgreSQL via DPAPI-protected connection credentials managed by [`tradeforge/postgres.py`](../tradeforge/postgres.py). Portable backups and isolated test runs continue to use SQLite.
