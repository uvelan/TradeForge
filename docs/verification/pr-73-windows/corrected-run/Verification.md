# PR #73 · Corrected Windows verification · FAIL

**Hold approval.** Seven jobs passed, six failed and the owner requested a stop during the remaining backend job. The runner records the interrupted backend as a seventh failure. Its Windows process exit was 4294967295. The overall exit was 1. No tests were restarted or retried.

Tested revision **2ed63a776cfc7d45ca47a157683e66a1b9f6744c** matched the branch and PR before and after testing. The findings commit is separate. Baseline 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf. Full Git history and clean diff. One execution on 14 December 2026 from 16:33:47 to 20:15:55 IST, wall time 13,328.87 seconds including cleanup. Python 3.13.14 x64, Node 24.14.0, npm 11.1.0, Playwright 1.65.1, Chromium 159.0.8154.6.

[Incident report](Investigation.md) · [Sanitized records and failure stacks](records.zip) · [Offline picker](offline.png) · [Saved MT5 fixture](saved-mt5.png)

## Results

|Job|Disposition|Passed tests|Failed tests|Seconds|
|---|---|---:|---:|---:|
|default|FAIL|243|10|1900.62|
|backend|Interrupted at 72% marker|—|—|13325.70|
|unit|PASS|59|—|4.63|
|build|PASS|—|—|13.37|
|restart|FAIL|—|—|54.20|
|recording|FAIL|18|7|319.33|
|availability|FAIL before collection|—|—|63.87|
|receipt|PASS|1|—|46.54|
|playback|PASS|3|—|75.78|
|bookmarks|PASS|2|—|62.77|
|recorded-clock|FAIL|20|1|169.95|
|mt5-clock|PASS|2|—|23.98|
|paired|PASS|2|—|81.51|
|midnight|FAIL during reopen startup|4|—|87.20|

**354 confirmed passes and 18 browser failures outside pytest.** Counts include four completed Midnight tests and both paired phases. Three other jobs failed at process or server level. The backend emitted 1,457 pass dots and one F before interruption, with the last completed progress marker at 72%. No final backend XML or traceback was produced. Progress markers are excluded from the confirmed totals. Backend failure identity, exact total, T10 results and final skips remain unverified. Availability never started any test. Midnight reopen and unrecognized phases did not run.

## Incident assessment

I placed writable TEMP and TMP under the persistent verification drive on K: instead of the prior C: temporary location. K: is a SATA HDD. C: is a SATA SSD. Backend elapsed time of 13,325.70 s was 7.85 times the previous completed 1,698.33 s despite incomplete execution. The 90-second sample observed intermittent high write latency. These measurements were taken after the failed browser jobs and cannot prove the cause of every failure. No durability, antivirus, timeout or retry settings were changed.

- **Default:** drawing count, blind learning, recorder outage, three research cases, scan export, statement reconciliation and two Strategy Builder tests failed. The focused shortcut and fresh-context bookmark test passed in 11.9 s.
- **Recorder restart:** SQLite was locked while setting synchronous=FULL in db.py:708. Restart hash comparison was not completed.
- **Recording:** automation and Forex Lab saves, forward-desk teardown, Coach feedback, recorded candles and two watch cases failed. The forward run reached a successful audit. Recorder creation took 12.13 s, and stop was unfinished at the test deadline. Both watch seeds returned 409. This does not prove the original order race returned.
- **Availability:** startup did not complete within the unchanged 60 s limit.
- **Recorded clock:** the Bookmarked USDJPY status did not appear within 5 s.
- **Midnight:** the historical, relocated and fixture cases completed. A loopback health read through Vite failed with WinError 10054 while starting the reopen phase. Direct API readiness had passed. No retained evidence identifies which process reset the connection, a port collision or the Uvicorn exit code. This was not source disappearance.

The ZIP contains Failures.md with exact test titles and raw stacks, trace-summary.json, counters and per-job XML/logs. Private paths and host labels are masked. Raw traces, videos and screenshots stay in the separate local evidence archive. The live investigation is a timestamped interim record.

## What passed and what remains open

The standalone source gate exited 0. All three file and location receipts matched at preflight, dispatch and completion. All 649 original files and 651 staged files matched their private inventories. The comparison checked 7 T10, 5 paired and 639 Midnight files. Source hashes alone do not prove numerical acceptance. The original checkout and local edits matched their fingerprints. All 28 assigned ports plus 4180 and 8000 were free after cleanup. No matching worker remained. The earlier practice launcher was stopped through its own receipt and left stopped.

The corrected single-process launcher ran separately on a new C: disposable profile. Launcher check and background startup passed. The official browser smoke passed with no failed HTTP responses, live MT5 requests, console errors or page exceptions. Both health endpoints returned 200 with execution disabled. Offline status, retained MT5 preference, explicit synthetic selection, Coach and Broker simulation were checked. A separate controlled saved MT5 check matched all ten M1 candles and the partition hash. Graceful stop, backup and restore-check passed for four files. This does not clear the separate development-server failures.

The frontend unit suite passed 59 tests including the new offline capability and sparse-tail cases. Source mutation, date and symbol isolation, strategy pin, five-dimension matching, confidence and protection assertions were reviewed. No completed backend verdict can be attributed to them.

## Reproduction and follow-up

Use the tested SHA, locked environment, approved snapshots outside temporary storage, and a fresh writable scratch root. The original command was:

    python scripts/verify_changes.py --base 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf --full --jobs 2

For the next authorized run, use adequately provisioned SSD scratch, keep evidence and read-only snapshots separate, retain worker startup logs and actual port assignments, and investigate remaining locks and 409 responses. Keep the original thresholds and durability. No rerun was performed.
