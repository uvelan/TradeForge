# Local schedule ownership

The service can stay up while the browser is closed. A market closure, clock boundary or recording segment does not stop the service. The original schedulers remain the default. Installing this code never starts the watchdog or changes a Windows task.

## Review and transfer

1. Use the manual API for the standard profile. Open **Market Terminal → Recordings → Operations → Schedule ownership**. Check the job, venue, saved settings, current owner and next check. Times use UTC for backup, New York time for the FX schedule and IST for Indian exchange hours. These are scheduling clocks. Feed quality and order authority are separate checks.
2. Choose **View reason** for disabled or unsupported jobs. Configure eligible work in the existing settings first. Stop old software that predates the ownership checks. Confirm any external task uses this version and the same profile. An older executable cannot see these guards.
3. For a supported job choose **Review transfer**. Read how late starts are handled, then confirm the new owner. A stale revision or active claim requires a reload. Closing the page does not cancel an accepted handoff.
4. Stop the manual API after checking active work and use the [supervisor launcher](SUPERVISOR.md) on the same profile. Ownership is independent of the desired service state. A paused or stopped service requires explicit resume. New work waits for successful ownership, store checks and a matching watchdog acknowledgement.
5. Check `GET /research/api/operations/jobs` for the current local schedule snapshot. The managed service permits this read. Only a trusted local manual tab can submit a transfer. Recheck ownership after profile moves or policy edits. A changed profile or setting can pause a transferred job until reviewed.

| Job | What the supervisor can do |
|---|---|
| Daily verified backup | Catch up within the same UTC date if the saved policy predates that slot. Preserve existing verification and destination rules. |
| Recording retention | Apply the existing retention policy to eligible completed tick recordings. Transfer only after reviewing the original policy. |
| Tick recording and recovery | Remain with the original interactive path. A scheduled start missed while the service was offline cannot be replayed as live capture. |
| Scheduled paper start | Remains with the original path and its freshness checks. No retrospective submission. |
| NSE and BSE research routines | Run eligible local work in the venue's dated windows. External refresh and coaching must be disabled. The archive download queue retains its own owner. |
| Midnight research | Replace the original capture and paper cycle with a local quality summary for the latest completed 05:05 New York weekday boundary. A summary can be empty. It proves neither data completeness nor a fill. |

The job state and last check refer to saved scheduler evidence. A lease reserves one occurrence for a bounded interval. The worker checks its token, settings and ownership before publishing. If the worker dies, recovery examines the saved receipt and original domain status. A completed occurrence cannot be replayed by switching owners.

If the research database is missing, the updated Midnight command stops because it cannot verify ownership. Confirm the profile and recover a missing store before restarting. Initialize a fresh profile through the manual API before running its first scheduled cycle.

## Worked examples · operations.ownership.v1

**Late start.** Suppose the backup was set yesterday for 01:00 UTC. Start at 02:10 UTC. The elapsed time is 70 minutes. If no backup or competing claim exists and the profile is safe to back up, the current day is eligible. A backup configured at 02:10 for that morning waits until the next day. A missed trade start has no equivalent catch-up path.

**Two operators.** Open the ownership screen in two tabs on an isolated profile. Review the same eligible job in both tabs. Confirm once in the first tab. The second tab must reject the outdated revision. Reload it and check the new owner. Return the job to the original owner after the exercise. Never use a live profile for this drill.

**Market wait.** A dated NSE opening can change only the NSE clock. If BSE has no verified schedule, its clock remains degraded. The New York clock follows daylight-saving changes. A weekly FX opening does not verify broker holiday availability. The local venue snapshot contains only state codes, transition times and optional metrics. Unknown queue, lag and data age values stay absent or null.

With the project Python environment activated and the locked frontend tools installed, run `node frontend/scripts/test-venue-clock.cjs` from the repository root for a disposable demonstration. It uses the mounted API and incident reader. The browser closes at a simulated 09:14:59 IST, the clock reaches 09:15:00 IST and a new browser page checks the opening and the earlier wait reason. No real provider time, price or trade is involved.

## Return to the original scheduler

Stop the supervisor, confirm the owner has exited and inspect in-flight work. Start the manual API with this code, reload ownership and explicitly transfer each affected job back. Review original provider and scheduled-task settings before returning Midnight. Reverting application code while a transfer remains active can bypass the guard. Keep ownership and completion receipts for reconciliation. Never run both versions against a profile at the same time.
