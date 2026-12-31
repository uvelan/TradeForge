# Faster local verification

Use a dedicated, clean TradeForge worktree. Choose the last verified ancestor as the baseline. A targeted pass covers only the jobs shown in the report. The runner never updates Git, installs packages, starts a broker terminal or reuses an old test result.

## Windows quick start

Use the same isolated environment across revisions while the locks match. Create the dedicated verification profile in [Windows setup](MARKET_DATA_WINDOWS.md) using `--verification` and both hashed lockfiles. Keep the runtime environment separate. Run `npm.cmd ci` in the worktree’s dedicated frontend directory. For browser jobs also run `node node_modules/@playwright/test/cli.js install chromium` there. Use a 64-bit Python 3.13 venv and Node 24. The commands below assume PowerShell at the worktree root with the venv activated.

```powershell
# Example for a branch started from the PR #65 merge
$base = '78c6d0ad267d36ba64feaa3fb5c6a4b591a6a0a0'
python scripts/verify_changes.py --base $base --plan
python scripts/verify_changes.py --base $base
if ($LASTEXITCODE -ne 0) { throw 'Check the verification report' }
```

The runner checks Python versions against the applicable runtime and verification locks, frontend package versions against the npm lock and the working tree before and after execution. Browser jobs also test whether pinned Chromium launches. Reinstall from the checked-in locks when they change or the installed packages drift. Run in a trusted environment. Version checks cannot detect modified package contents.

## How selection works

| Changed paths | Checks selected |
| --- | --- |
| Recorder browser tests, RecordingHub, RecordingSchedule, RecordingWatch or their recorder styles | Recorder, offline outage, frontend units and production build |
| Recording engine, recording hub, watch and alert APIs, engine and watch tests or restart verifier | Eight backend recorder files, two-process restart, recorder and outage browser checks |
| Paired replay verifier, capture or reopen spec | Paired capture and reopen |
| Runner or its tests | Runner tests, recorder and offline outage browsers |
| Only README.md, verification guides or the recording signal monitor guide | Git diff check only |
| Shared code, dependency locks, unrecognized files or explicit `--full` | Full automated suite |

Changes combine their checks. Both sides of a rename count. Known recorder checks also include the standalone offline outage spec when that file alone changes. Use one verified baseline across a batch of fixes. A non-ancestor, an empty diff or a dirty checkout stops the comparison. To retest the current commit without a baseline use `--full` alone.

The default runs two independent jobs at a time. Use `--jobs 1` on a constrained machine or `--jobs 3` to try more concurrency. Each Playwright suite keeps one worker and zero retries. Each job receives an isolated temporary directory, application storage, loopback port pair and an MT5 import guard. The runner isolates suites from each other. Avoid running two copies in the same worktree because the production build uses a shared output directory.

## Full verification and evidence

The full plan runs pytest, recorder restart checks, frontend unit tests, the build, default Playwright, seven specialist browser suites, paired replay and recorded Midnight. Supply approved read-only input directories through the environment before starting.

| Variable | Directory |
| --- | --- |
| TRADEFORGE_T10_SOURCE_STORAGE | Pinned T10 storage root |
| TRADEFORGE_COMPARISON_SOURCE_DIR | Research directory with the Nov 13, 2026 M5 catalog and market partitions |
| TRADEFORGE_MIDNIGHT_QUOTES | Original recorded MetaQuotes-Demo quote directory |

```powershell
python scripts/verify_changes.py --full --plan
python scripts/verify_changes.py --full --recorder-runs 3
```

### Source integrity

For a full cycle, use three separate, read-only snapshots outside the Windows temporary directory. Keep application storage, the worktree and evidence output separate from the snapshots. The PR 73 local staging script sets the three process variables. Retain its private approval inventory and compare it before and after testing. Do not commit local paths or source data.

With the environment configured, run `python -m scripts.verification_sources` from the root to check only the sources. This standalone command does not run tests or certify the release. It reads the two catalog snapshots in immutable mode. Supply checkpointed copies with no uncommitted WAL data. T10 needs its research catalog and reference CSVs. Paired uses its own research catalog. Midnight requires manifest.json and the exact Parquet partition set from the repository's historical manifest.

The verifier now checks required inputs before workers start. A missing or damaged mandatory input blocks a full run immediately. Use `--plan` to inspect selection without those sources. Only the consuming job receives its source variable. The runner checks hashes again before dispatch and after completion. Compare source_preflight and source_final in report.json and the source receipt on each dependent job. These receipts cover the selected files and local path identity. Their digests use a different format from the independent Windows staging inventory. A changed copy is an integrity failure to investigate even if its origin is unknown.

The recorder runs once by default. Use `--recorder-runs 3` for a race recheck. All repetitions count and a failure stays visible. The full plan covers automated checks. Keep manual responsive reviews, dedicated load benchmarks, source inventories and separately authorized demo verification distinct.

The terminal prints the fresh evidence directory. Use `--out` to supply a new directory outside the checkout. Keep report.json, per-job run.log, test XML where generated and failure artifacts. The report identifies the tested revision, baseline, changed files, lock hashes, command arguments, timings and exit codes. Compare the same plan with one and two jobs on the same machine to measure elapsed time.

Exit 0 means the selected checks passed. Exit 1 means a check failed. Exit 2 means verification was blocked, for example by missing paired or Midnight data or an unexpected skip in the collected XML. Only the Windows POSIX FIFO skip is expected. A failure takes precedence over a blocked check. Treat interrupted or incomplete reports as unverified.
