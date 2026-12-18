# Operations center

Open the bell in either market header for the [activity inbox](ACTIVITY_INBOX.md), historical event replay and optional notification settings. Before a same-profile restore, disable external delivery and forget the saved recipient.

See [schedule ownership](SCHEDULE_OWNERSHIP.md) to review local jobs, transfer eligible work to the opt-in watchdog and return it to the original scheduler.

Open **Market Terminal → Recordings → Operations**. Viewing the panel reads local state. It does not request terminal prices. Existing watch rules, the UTC recording schedule and strategy monitoring retain their own switches. The new jobs start disabled, run only while the local API is running and do not install a service or OS task.

## Health and diagnostics

- Check the latest session, pinned feed, per-symbol quote age, retry state, missed polls, overlap duplicates, empty reads and worker queues. An active feed requires a valid recorder lease and recent, non-future market times for every symbol. A quote over 30 seconds old is stale. A recent heartbeat alone does not establish live market coverage.
- Check the status of paper accounts, expired research leases, signal monitoring, blocked jobs, storage and the latest backup. **Check catalog integrity** runs SQLite integrity and foreign key checks on the two standard catalogs through read-only connections. Unavailable catalogs are reported separately. Use **Reconcile ledger** on individual paper accounts to replay their source evidence.
- Jobs publish local notices in **Forex Lab → Inbox and health**. A revision check rejects competing edits. Reload settings before reapplying an edit. Saving a new revision supersedes outstanding unclaimed recovery and paper starts from previous revisions. A job already claimed can finish.
- The new operations policy is bound to the database location. A relocated profile requires a new opt-in. Check older recording schedules and automation settings separately before starting a restored profile.

## Recording recovery

**Recover interrupted ticks** permits additional read-only MT5 history requests. Enable it before the next original tick recording. It only applies to the latest pinned recording and its automatically linked children. It does not activate previously failed sessions, sampled quotes or manual recovery chains.

A source timeout, exhausted source-unavailable retries or an expired recorder lease can create one child per failed parent. Retries wait at least 5, 15 and 45 seconds, with a maximum of three children. Each retry must start within ten minutes of the interruption. An active or newer recording, explicit stop, clean shutdown, feed change, missing feed, history conflict or ambiguous clock blocks this automatic path. The existing recorder still checks source identity at the terminal.

The child starts at the exact unread cursor and keeps the original cutoff. It may continue recording until that deadline. The parent remains sealed. Compare or download each session separately. Recovery cannot repair earlier missing quotes or resume an existing paper account. Turn recovery off and stop the active recording to discontinue automatic work.

## Scheduled paper testing

1. Finish a [tick backtest](FORWARD_TESTING.md) with automated strategies and at least one closed trade. A backtest used here is a simulation.
2. Select that backtest under **Scheduled paper account**. Check the ordered symbols, feed, frozen versions, risk caps and costs. Save the policy.
3. Separately configure **Schedule & retention** for the original recording. Enabling the recording schedule permits read-only MT5 requests. Manual recordings and recovery children never start an automatic account.
4. The first synchronized, fresh poll within 90 seconds of a scheduled start must match the earlier backtest. The account uses its frozen strategy versions and limits. An incompatible feed or archive is rejected. Only one account may attach, including when an operator acts concurrently. Look for the outcome under **Last scheduled start** and **Paper trading → Forward testing**.
5. Turn this option off to prevent future starts. Use **Emergency stop** for a running account. A missing final price leaves open exposure marked UNPRICED. No broker orders are routed.

## Daily backup and recovery

**Daily verified backup** uses the standard storage layout. Select a UTC time in a quiet period. The API checks every 30 seconds after the next scheduled time, defers while workers are busy and can catch up later on the same UTC day. Missed days are not backfilled. The storage folder's sibling is used, for example `storage-backups/tf-daily-2026-12-13`. Existing backups are never overwritten or automatically deleted. Keep enough disk space and arrange a separate off-device copy.

The job checks both SQLite catalogs, archived files and receipts before publication. Concurrent changes can invalidate a capture. Failed attempts wait at least five minutes, with up to three normal attempts per day. A one-hour stale claim can be reclaimed. Recovery verifies an already published snapshot against its original daily job ID before acknowledging it. Verify and restore to a fresh location using [the backup CLI](FOREX_LAB.md#backup-recovery-and-rollback). Preserve the pre-upgrade profile for rollback.

## Windows Codex verification

Use one clean, detached full-history worktree at the exact PR head. Compare the remote SHA before and after. Follow [local verification](LOCAL_VERIFICATION.md) and [Windows setup](MARKET_DATA_WINDOWS.md) with locked dependencies, pinned Chromium, the offline terminal guard and all three approved read-only sources. Use disposable storage and keep the original checkout unchanged.

```powershell
python scripts/verify_changes.py --base 5d117b39ef5a8c8a27e9fd3a1d34586eb1189355 --full --jobs 2
if ($LASTEXITCODE -ne 0) { throw 'Inspect the verification report' }
```

Check test_operations.py, test_ops_backup.py, test_ops_soak.py and operations.spec.ts. Confirm default-off policies, revision conflicts, competing claims, feed mismatches, cancellation, stale leases, same-day crash recovery, corruption refusal and the 320-pixel panel. The accelerated eight-hour run records 96,000 distinct ticks, excludes overlaps, closes the controlled position and verifies the final ledger from a separate process.

Retain the unreadable archive check, dual-pane drawing, four charts at 1366×768 and 1440×900, and all availability checks including winter decoy, bounded quick at receipt and Dukascopy UTC. The availability suite builds a temporary instrumented bundle with the existing chart probe. Assertions, zero retries and timeouts remain unchanged. Keep logs, XML, failure artifacts, inventory, release of ports and worker cleanup. Report PASS, FAIL or BLOCKED. No edits, commits, merges, live terminal use, OS jobs or GitHub Actions checks.
