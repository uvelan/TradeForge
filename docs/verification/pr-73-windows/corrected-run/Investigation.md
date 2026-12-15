# PR #73 · Interim failure investigation

The backend was later stopped at the owner’s request. See [final disposition](Verification.md).

14 December 2026 at 20:09 IST. Python PID 21980 is still running. No reruns, timeout or durability changes, process intervention or security-setting changes. Six of the 13 completed jobs failed. The current release verdict is FAIL. This snapshot is separate from the final report.

## First attempts

The linked [full failure record](records.zip) gives each test name, source location, message and stack as reported by Playwright, plus complete restart, availability and Midnight logs. [Network timings](records.zip) are from retained traces. No failure was retried.

|Job|Seconds|Observed|
|---|---:|---|
|Default|1900.62|243 passed, 10 failed. Drawing count 3 vs 4, missing Needs review, missing FAILED outage state, pretrade close request disposed, two Chart capture saved waits, scan export timeout, RECONCILED heading missing, two Definition saved as version 1 waits. Shortcut test passed in 11.9 s.|
|Restart|54.20|Worker 1 failed before restart comparison. verify_recording_engine.py:33 → tick_capture.py:81 → db.py:805,716,708 → PRAGMA synchronous=FULL → sqlite3.OperationalError: database is locked. Recover and attach workers also logged lock failures. Parent subprocess.CalledProcessError exit 1.|
|Recording|319.33|18 passed, 7 failed. Automation Saved PASS, Forex Lab Saved R-, forward-desk 30 s timeout at final stop, coach Revisit this step, recorded candles empty latest vs two symbols, two watch fixture HTTP 409s.|
|Availability|63.87|Zero executed. Uvicorn PID 6648 printed Waiting for application startup. Error: Timed out waiting 60000ms from config.webServer.|
|Recorded clock|169.95|20 passed, 1 failed. saved-mt5.spec.ts:79 waited 5 s for Bookmarked USDJPY on unknown clock, unattached, no range.|
|Midnight|87.20|Four passed. Reopen and unrecognized did not execute. verify_saved_midnight_browser.py:80 → frontend_preview:39 → GET /api/health → httpcore.ReadError → httpx.ReadError: [WinError 10054] An existing connection was forcibly closed by the remote host.|

## What changed and what the data establishes

At 20:09 the backend had spent about 12,900 s (~7.6 times the prior complete 1,698.33 s), with the last completed pytest progress marker at 68%. A failure marker appeared before 25%. Exact failure details await pytest completion. Current and previous timing are not controlled A/B samples.

I set TEMP and TMP to the K: verification directory for this run. The prior verification used C: temporary storage. This moved SQLite databases, WAL, pytest fixtures and Playwright artifacts to a rotating drive. K: is Disk 0 ST2000DM005 SATA HDD (301.6 GB free). C: is Disk 1 SanDisk SD7SN6S SATA SSD (2.46 GB free). Both local fixed NTFS, neither the USB disk nor a network drive. No reparse points or OneDrive roots on these paths. Third-party synchronization cannot be ruled out.

The 90-second sample averaged K: 188.81 ms per sampled transfer/write interval, peaking at 1,147.57 ms, with mean queue 0.488 and peak 5.25. C: averaged 0.96 ms and queue 0.010. These are averages of one-second counter values including idle samples. The earlier ten-second window showed K: 0.79 ms, so stalls are intermittent. At 16:55 the K: queue was 7. CPU averaged 15.75% over eight logical processors, pytest 2.92% of one CPU. Available RAM 5,608 MiB, committed 54.27%, page reads 1.71/s, no pages written out, pagefile 0.55%. No evidence of sustained CPU or memory saturation. Defender reported disabled and no MsMpEng process. Kaspersky registered in Security Center, no attribution to antivirus. At the later sample there were two Python launcher/interpreter pairs for the runner and pytest and no identified verification Node/Chromium workers. Other processes were left alone.

## Actual paths

- User TEMP and TMP USER_HOME\AppData\Local\Temp. No user TMPDIR.
- Parent verification TEMP, TMP and Python gettempdir() RUN_ROOT\tmp. Parent TMPDIR unset.
- Backend scratch RUN_ROOT\tmp\tf-check-2syuwif4. Child TEMP, TMP and TMPDIR all point here by scripts/verify_changes.py. The actual pytest and temporary profile paths confirm Python resolves this root.
- Pytest test databases below scratch\pytest-of-USER\pytest-0\<case>\test.sqlite3. Example test_worker_creates_and_retrac1\test.sqlite3.
- Runner application default scratch\offline\research. Root conftest.py replaces it for pytest with scratch\tradeforge-pytest-g_25ay1g\research. Client fixtures redirect db.DATABASE to the individual test directory. Other jobs use independent temporary directories that have since been cleaned up.
- Runner evidence RUN_ROOT\tmp\tf-evidence-q0fakfih. Worktree USER_HOME\.codex\worktrees\tf73-2ed63a7\TradeForge. Separate launcher used USER_HOME\AppData\Local\Temp\tradeforge-e2e-release-2ed63a7.

## Causality and remaining uncertainty

Several unrelated calls took seconds, including overview 24.70 s, drawing writes 17.38 s, Forex Lab study POST 12.13 s and recorder creation 12.13 s. The forward-desk trace has preview, two commands and audit HTTP 200, followed by an incomplete recorder stop. No direct evidence of a synchronization race recurrence. The two watch seeds returned 409, but the retained trace bodies do not establish why. Slow HDD-backed SQLite and concurrent writes are the leading common explanation for prolonged runtime and several timeouts. The restart lock is confirmed. The other failures cannot all be assigned to that cause.

Midnight's direct Uvicorn readiness gate had succeeded before Vite startup. It was the loopback Vite proxy health read that reset, not a browser assertion or a missing source. The helper catches ConnectError, not ReadError. Dynamic ephemeral ports are selected by bind then release. No EADDRINUSE or explicit port conflict was recorded. The temporary API and Vite logs were not retained when the helper exited. Uvicorn child exit code, port numbers and reset initiator cannot be reconstructed. The outer job exit code does not establish Uvicorn's. Preserve child logs, ports and exit status on a future authorized run. Keep immutable sources persistent and place writable scratch on an SSD with ample free space. No changes were made to the running verification.
