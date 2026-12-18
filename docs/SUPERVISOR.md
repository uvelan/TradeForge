# Opt-in Windows supervisor

The supervisor runs one local observation API without a browser. It has no fixed session length. It checks both stores and serves selected local reads. Scheduled work defaults to disabled. Only explicitly [transferred local jobs](SCHEDULE_OWNERSHIP.md) can run after the watchdog confirms readiness. It starts no recorder, broker connection, paper order path or strategy worker. A healthy API does not establish live feed readiness.

See the [independent health dashboard and incident inbox](SERVICE_HEALTH.md) for startup failures, sign-in issues, disk warnings and recovery history.

## Try a disposable profile

Use the project virtual environment in a dedicated PowerShell window as the Windows profile owner. The launcher installs no service, task or automatic sign-in. No arguments select status. A new profile is disabled until the operator starts it.

~~~powershell
$env:TRADEFORGE_STORAGE = Join-Path $env:TEMP ("tf-observation-" + [Guid]::NewGuid())
$env:TRADEFORGE_DATA_DIR = Join-Path $env:TRADEFORGE_STORAGE 'research'
$env:TRADEFORGE_STORAGE
.\start-supervisor.ps1 start -Port 18080
~~~

The first command window stays open for the watchdog. In another project PowerShell window, set the same absolute storage path printed above. For example, replace the placeholder below with that path. Use a free port. Never stop an unrelated process to free a port.

~~~powershell
$env:TRADEFORGE_STORAGE = '<absolute disposable storage path>'
$env:TRADEFORGE_DATA_DIR = Join-Path $env:TRADEFORGE_STORAGE 'research'
.\start-supervisor.ps1 status
Invoke-RestMethod http://127.0.0.1:18080/api/health
.\start-supervisor.ps1 pause
.\start-supervisor.ps1 status
.\start-supervisor.ps1 watch
~~~

Expect RUNNING intent and READY service with matching generation in health before pause. Pause records PAUSED immediately. Wait for STOPPED before resuming. The watch command respects PAUSED across restarts. Run `.\start-supervisor.ps1 resume` in the first window to start a fresh generation on the recorded port. Use `.\start-supervisor.ps1 stop` in the second window and wait for STOPPED when finished. A paused or stopped profile requires explicit resume. A second start while the watchdog is active fails without changing intent.

## Scope and recovery

- Without overrides, the profile is storage under the project root. The supervisor requires research under that directory. A first start can create both stores and run normal schema initialization. Use a separate profile for trials. Follow the existing PostgreSQL backup runbook before an upgrade.
- Run under the Windows account that owns the DPAPI binding. A bound PostgreSQL profile needs its WSL database. Supervision rejects mixed PostgreSQL and SQLite bindings. The API launchers reject linked or aliased database files and SQLite sidecars. Normal startup can create or update storage through schema initialization.
- MT5 requires an interactive session and remains disabled here. The managed API permits only local GET requests to /api/health, /api/datasets, /research/api/health, /research/api/datasets, /research/api/journal and /research/api/operations/jobs. Manual launchers share the API locks and skip transferred jobs.
- The foreground watchdog owns a separate lock. Child processes bind only to IPv4 loopback. A successful health check must identify the new generation and verify both stores. The private pipe carries short-lived readiness acknowledgements and signals shutdown on EOF. No command kills by PID.
- Service state moves through STARTING, RECONCILING and WARMING before READY. A failed startup, lost child or repeated failed probes produces DEGRADED with a retry time. Startup has a 120-second grace period. Retries back off from 2 to 60 seconds while intent is RUNNING. A child that cannot stop within 15 seconds halts supervision. Inspect the API owner before retrying.
- If the foreground watchdog closes unexpectedly, the child requests shutdown. Use watch to recover a RUNNING profile. Nothing relaunches the watchdog automatically. Use pause or stop for a durable operator request. Closing a browser has no effect.
- The profile's .runtime directory contains intent.json, status.json with the last 20 transitions of this run, a listener identifier and OS lock files. Never delete a lock to force ownership. Corrupt or copied intent blocks startup. Verify the profile and restore the correct intent only after checking all owners. Status reports stale or missing supervision. An active manual owner may also prevent a stopped profile from reporting STOPPED.
- To roll back, stop supervision, verify STOPPED and explicitly return transferred jobs through Operations using the current manual launcher before restoring older code. Close disposable shells to discard environment overrides. A manual launch is independent of supervisor pause.

Run the isolated ownership, recovery and managed API tests with the project Python interpreter.

~~~powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_supervisor.py tests/test_observation_api.py
~~~
