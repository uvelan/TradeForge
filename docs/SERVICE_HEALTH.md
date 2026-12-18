# Service health and incident inbox

Use this reader when the trading API, database or browser is unavailable. It reads local supervisor evidence independently. It cannot start a job, send an order, sign in to a provider, or repair a database.

## Open a disposable profile

Use the same PowerShell profile paths as the [supervisor](SUPERVISOR.md). For a new test profile start in a dedicated PowerShell window.

~~~powershell
$env:TRADEFORGE_STORAGE = Join-Path $env:TEMP ("tf-health-" + [Guid]::NewGuid())
$env:TRADEFORGE_DATA_DIR = Join-Path $env:TRADEFORGE_STORAGE 'research'
$env:TRADEFORGE_STORAGE
.\.venv\Scripts\python.exe -B -m scripts.service_health
.\.venv\Scripts\python.exe -B -m scripts.service_health --serve
~~~

Without `--serve`, the command prints a single JSON snapshot. With it, open the printed IPv4 loopback URL. The default port is assigned by the OS. Use `--serve --port 18081` for a fixed free port. The page refreshes every five seconds. Ctrl+C stops only the reader. The reader binds locally, accepts same-origin reads only and sends no external notifications. Like the supervisor, it assumes a trusted local machine. Other local processes can read its port.

A new profile shows disabled until the operator explicitly starts supervision. To exercise independent reporting, copy the printed profile path into both environment overrides in a second shell as described in the supervisor guide. Start supervision there, close the browser and reopen the reader URL. Select a transition for its reason and corrective action. Stopping or pausing supervision leaves the reader available.

## Interpret the evidence

- The service state reports watchdog and API checks on the two local stores. A fresh watchdog heartbeat does not prove continuous quote coverage. An absent watchdog with running intent or a stale heartbeat needs investigation.
- If the API cannot start, check the affected scope. A database incident may require the local WSL database. A blocked profile calls for checking access and bindings. A sign-in failure calls for the Windows account that owns the protected profile, or the affected provider when a venue reports expired credentials. The reader never decrypts secrets or polls providers.
- The Windows session indicator measures the connection state of the reporting process’s own session. It does not verify desktop unlock, terminal readiness or broker login. Available memory refers to the host. A disk warning is raised below 1 GiB free on the profile volume. This warning does not change operating limits or delete files.
- Venue Ready means scheduled hours only. A venue may be closed, degraded or awaiting acknowledgement independently of the API. Unknown queue size, lag or data age means no usable measurement was supplied. Managed jobs show Local only for an acknowledged scheduler reporting enabled local work. Observation mode grants no broker authority.
- A disconnected reader shows its last view as stale. Ignore previous green states until fresh evidence returns. An unavailable inbox or full disk can prevent persistence. Keep the current profile intact and restore access before trusting the history.

## Persistence and limits

The watchdog stores up to 160 recent transitions in the profile's `.runtime/incidents.json`. Rows contain fixed scope and reason codes, UTC times, states and optional retry times. The page presents times in IST. The inbox includes start, retries, failures, recoveries, operator requests and observed changes to disk or interactive session. Consecutive heartbeat polls do not create duplicate notices. A temporary write failure leaves recent watchdog changes pending for the next successful write. Unwritten changes cannot survive a process crash. The command warns if an operator event cannot be recorded.

A child can publish a fixed code in `failure.json` for its current generation. The watchdog accepts that evidence for up to two minutes. No raw exception, account name, symbol or broker payload is sent to the browser. A missing watchdog cannot observe an outage while it is down. The reader reports that absence directly from intent and ownership. It never uses a stale generation to report current venue state.

The optional `venue-status.json` contract is version 1. It carries the active generation, an ISO UTC heartbeat, optional boolean `managed_jobs`, venue rows and at most 50 recent transition events. Each row has `venue`, `state`, `reason`, optional `next_retry`, and nullable `queue_depth`, `lag_ms`, `data_age_ms`. Events include `at`. A report older than 60 seconds, from another generation or in the future is unusable. Unknown reason codes have a generic explanation. The reader does not own venue clocks or job scheduling.

## Isolated checks

~~~powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_service_health.py tests/test_supervisor.py tests/test_observation_api.py
$env:TRADEFORGE_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
node frontend/scripts/test-health.cjs
~~~

The browser check uses the frontend's locked Playwright dependencies and installed Chromium. It creates a disposable profile and a synthetic venue event while the browser is closed, then exercises selection, warnings and layout at 390 and 1440 pixels. This fixture does not qualify the scheduler or a live provider.
