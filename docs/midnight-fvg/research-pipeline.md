# Midnight research pipeline · Phases 11–13

The [rejection audit](rejection-learning.md) recalculates research estimates without changing trading decisions. The existing monitor and paper portfolio are the only publishers of their respective ledgers. Neither consumes learner output. The registered sources, broker identities, economic calendar, execution simulator, emergency stop and portfolio limits remain pinned.

## Storage and performance

Keep the original broker archives, registered ledgers, reports and TradeForge database in their existing locations. Use a local SSD for the disposable SQLite research database. The cache contains compressed, checksummed JSON with derived features, scores and completed session results. There is no database migration and no secondary copy of credentials. This assumes a trusted local computer. Cache hashes detect corruption and do not authenticate a malicious local writer.

From the repository root in PowerShell, use the following commands for a one-time replay and a repeatable benchmark. Adjust the drive and completed New York date for your machine.

```powershell
$py = '.\.venv\Scripts\python.exe'
$cache = 'D:\TradeForge\Midnight'
& $py -m scripts.midnight_rejection_audit --through 2026-12-17 --workers 3 --cache-dir $cache
& $py -m scripts.midnight_benchmark --through 2026-12-17 --workers 3 --cache-dir $cache --repeats 3
```

Omit both options for a serial, uncached rebuild. Parallel execution uses at most one process per broker. Results are joined in deterministic order. An in-memory feature index is shared across days within each replay. The SSD holds the persistent derived dataset. A warm run rechecks the study pins and original tick hashes. Changes to the audit code, numerical runtime, study, receipts or earlier observations invalidate the relevant derived results. A broken cache entry is recomputed. For a damaged SQLite file, give the worker a fresh cache directory. No original data is needed from the cache.

The benchmark uses fresh temporary databases, then reuses them for incremental runs. It rejects any difference in the canonical report hash. It measures audit wall time inside the Python process, including worker startup. It does not flush the OS file cache, measure GPU speed or isolate the SSD contribution. Local results for 1,679 observations through December 17 on the i7-9700K with 32 GB RAM were as follows.

| Replay | Runs in seconds | Median |
|---|---|---:|
| Serial, no derived cache | 22.955, 22.349, 22.016 | 22.349 s |
| Three processes, fresh databases | 14.561, 14.582, 14.611 | 14.582 s |
| One process, populated databases | 4.715, 4.532, 4.645 | 4.645 s |

All nine outputs matched SHA-256 `2c42bde83c2f925b487ce810b1195122eb384f0e1e5fdc2267fda0904c0fbf0a`. The incremental benchmark had six cache hits and no new sessions. New sessions require additional work.

## Collection and recovery

Use the existing registered studies described in [paper validation](paper-validation.md). The offline default processes existing captures. Only explicit `--capture` or installation of the collecting task enables broker requests. The worker requires a connected MetaQuotes Demo terminal for MT5. Exness and the Dukascopy mirror publish on their own schedules. Use one collector per profile. Retire earlier first-session or watch processes before unattended use.

```powershell
& $py -m scripts.midnight_daily --cache-dir $cache --workers 3
& $py -m scripts.midnight_daily --capture --cache-dir $cache --workers 3
```

The second command runs one collecting cycle. For continuous use choose either `--watch` on that command or the following Windows installation. The task runs at sign-in and hourly at five minutes past the UTC hour while the current user is signed in. It uses limited rights and stores no password. It runs the code from this checkout, so keep the checkout on a trusted revision with its virtual environment available. Pause the task before switching to unreviewed code.

```powershell
.\scripts\install-midnight-daily.ps1 -CacheDirectory $cache
Get-ScheduledTaskInfo -TaskName 'TradeForge Midnight Research'
Disable-ScheduledTask -TaskName 'TradeForge Midnight Research'
```

The last command pauses future runs. Re-enable with `Enable-ScheduledTask` or remove the schedule with `Unregister-ScheduledTask` using the same task name. These operations do not delete research data. For the separate one-way paper emergency stop see [paper validation](paper-validation.md).

- No collection before 05:05 New York. Weekends are skipped. The oldest unrecorded weekday is tried first, at most one per feed per cycle.
- Temporary provider delays wait 15 minutes to six hours with exponential backoff. Collection retries on the first poll after the deadline. Offline checks preserve pending retry deadlines. A late provider never supplies invented quotes or another broker's prices.
- A changed receipt, corrupt local archive or other verification failure blocks the cycle and gives a nonzero one-shot exit. Inspect the scheduled task and the affected feed in `daily.json`. Resolve the source issue before retrying. The last verified report stays in place. The worker rechecks the paper emergency stop under its publication lock before replacing a report.
- A failed download is discarded with its temporary staging directory. A verified bundle is retained before scoring. A retry after a scoring interruption revalidates the bundle without redownloading. Invalid or changed receipts require investigation and are never overwritten.
- Existing registered scorers verify the shared control and enforce the original risk gates. The separate research replay verifies quote-side labels, features and outcomes. New day scores see only earlier resolved observations. Late arrivals invalidate subsequent dependent snapshots while other feeds keep their own history.
- Status and results are atomically replaced under `storage/runtime/midnight-rejection-audit`. Inspect `daily.json` for capture state, next day, retries, missing receipts, monitor errors, cache counters and result digest. `pending` means incomplete evidence. A successful process exit does not imply every broker published. A stale timestamp or a state stuck on `running` warrants checking the scheduler and source integrity.
- Local broker data, generated reports and cache files stay outside Git. A clean checkout requires its own compatible registrations, calendars, broker archives and pinned training database to replay these historical numbers.
