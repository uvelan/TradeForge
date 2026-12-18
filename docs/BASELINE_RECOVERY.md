# Offline recovery baseline

This procedure checks recoverability before changing the trading engines. Use the project Python environment from the version that created the evidence. All report commands are local. Keep profiles, receipt hashes, archives and raw command output out of Git. Review only aggregate results externally.

## Establish the reference

1. Record the approved code revision and run `python -B -m scripts.baseline_report --workspace .`. Inspect the branch and diff separately. The status digest covers tracked status and filenames, not file contents. The report omits credential values and local paths. Environment presence is scoped to this process. It cannot prove provider access, a scheduled task's health or whether Windows has saved credentials.
2. Check each store binding and the standard layout flag. An overridden research path needs a separate backup plan. Inventory study, calendar, quote and manifest overrides separately. Metadata includes source dates for restored saved daily and minute series. Missing rows mean no local records. They do not establish provider availability.
3. Follow the [PostgreSQL guide](postgresql.md) for an independent export and isolated database restore. Keep the production API stopped and account for other writers. Use fresh, private destinations with sufficient space. Use only the disposable restore database for the mutation checks. Grant CONNECT for the application and reader roles on the disposable database if needed. Never run provisioning or cutover for this check.
4. In addition to the standard portable export, seal external evidence with `python -B -m scripts.baseline_files NEW_ARCHIVE --capture-from STORAGE`. Run `python -B -m scripts.baseline_files NEW_ARCHIVE` independently and compare the digest with the retained capture result. The new archive must be outside storage and its parent must exist. The tool verifies the staged copy against the source before publication. A different pre-existing destination is never reused.
5. Compare `python -B -m scripts.baseline_receipts BACKUP RESTORED` in the same code environment. The tool requires the original manifest and a separate restored profile without the manifest. It compares the catalog, research data, journal, archives and publication references using fresh processes. It rejects sidecars. Do not open either input with a running application.
6. Run `python -B -m scripts.baseline_report --workspace . --restored RESTORED --postgres-restore RESTORE_DB`. The database name must match the disposable naming convention. This compares typed table rows, table membership and exported incremental ID high-water marks through a read-only connection. Verify the restore before running mutation tests that could advance sequences. Changes between the two snapshots require investigation. Preserve both and repeat with new targets if necessary.

The supplemental scope is enumerated in [baseline_files.py](../scripts/baseline_files.py). It includes current default forward receipts, paper registrations, stops, calendar and research data formats, including Parquet files. Check the reported missing or empty roots. New locations, other file types, external overrides, broker exports, model binaries and third-party licenses require separate coverage. The receipt identifies matching bytes. It does not authenticate an untrusted source. Keep a protected independent copy of the receipt. The portable and supplemental captures are separate snapshots. Verify their time boundaries before a recovery. The PostgreSQL-only cache, roles and profile binding require the separate database procedure.

## Behavioral comparison

| Path | Evidence and timing | Capital and recovery boundary |
|---|---|---|
| FX forward | Committed MT5 tick windows, closed bid bars, later eligible fills and frozen schema 2 versions | USD account, position per symbol, cash in cents, halt on stale quotes. Never move an open account to a new recording implicitly. |
| Midnight | Schema 3, dated calendar, pinned study and decision cutoff | Historical decisions have their own evidence. No authority to submit a forward order. |
| EURUSD forward study | Registered complete FX days and same-feed GBPUSD peer | Post-close observations, separate paper receipts and stop marker. No intraday execution. |
| Indian cash | Venue calendar in IST, closed bars, next eligible prices, displayed depth for forward | Whole shares, INR paise, fees and shared capital. Retain the current once-used flag and emergency halt until a versioned replacement is tested. |

Run the focused baseline tests on disposable profiles only.

```text
python -B -m pytest -q tests/test_baseline_files.py tests/test_baseline_receipts.py tests/test_baseline_strategies.py tests/test_forex_backup.py tests/test_restore_rehearsal.py
```

The strategy fixture freezes expected outcomes, moves the source out of reach and replays restored inputs in a separate process. It checks a schema 2 simulated fill chain, a schema 3 decision and an Indian range trade. Results describe the fixtures only. No running application, real quote, model or broker account is required.

## Failure and rollback

On a mismatch keep the service offline and retain the failing evidence privately. Compare original and restore manifests, pending writes, schema versions, paths and source timestamps. Verify an independent backup in a fresh destination. Never overwrite or rebind an active profile during diagnosis. Older code should read only a matching portable copy with its normal startup workers disabled. A completed rehearsal grants no permission to restore over production.
