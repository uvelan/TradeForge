# Local Codex · Consolidated Windows verification

Verify the complete Market Data Engine branch in one offline cycle. Do not change tracked files, push, merge, inspect hosted workflows or contact a live terminal. Do not use the operator's ordinary database as application storage. Never submit orders or modify accounts. Report every failure and missing input separately.

## 1. Pin the revision

Use the expected SHA in the handoff. From the existing TradeForge checkout, record the original status and remote URL. Verify the remote is uvelan/TradeForge and fetch the branch. Stop if the remote has moved away from the requested revision. Preserve existing edits. Use a new detached worktree, a fresh 64-bit Python 3.13 environment, Node 24 and the checked-in locks.

```powershell
$branch = 'codex/market-data-engine'
$root = Join-Path $env:TEMP ('tf-engine-' + [guid]::NewGuid().ToString('N'))
$evidence = Join-Path $root 'evidence'
New-Item -ItemType Directory -Path $evidence -Force | Out-Null
git status --porcelain=v1 | Set-Content "$evidence/original-before.txt"
git fetch origin $branch
$head = git rev-parse FETCH_HEAD
$head | Set-Content "$evidence/revision.txt"
# Compare $head with the expected full SHA before continuing.
git worktree add --detach "$root/TradeForge" $head
Set-Location "$root/TradeForge"
git merge-base --is-ancestor 169bac169b2e206c5be36830791ff3998b73264a HEAD
git diff --check 169bac169b2e206c5be36830791ff3998b73264a HEAD
python -m venv "$root/venv"
$python = "$root/venv/Scripts/python.exe"
& $python -m scripts.dependency_profiles --verification --out "$root/verification.lock"
& $python -m pip install --require-hashes -r "$root/verification.lock"
& $python -m pip check
```

The [verification profile](implementation/environment/README.md) combines the runtime and developer locks for pytest and its supporting tools. For the public-only Windows verifier add `--public` to profile generation to omit the MT5 package and use `--windows-public`. Keep the import guard below in either case. Use the installed Python 3.13 executable directly if needed. Capture command lines, stdout, stderr, actual exit codes and durations for all steps. Fail the corresponding check on a nonzero exit. Do not mask failures with a logging pipeline.

## 2. Isolate the terminal and storage

```powershell
$env:TRADEFORGE_STORAGE = Join-Path $root 'offline'
$env:TRADEFORGE_DATA_DIR = Join-Path $env:TRADEFORGE_STORAGE 'research'
$env:TRADEFORGE_E2E_PYTHON = $python
$env:TRADEFORGE_E2E_API_PORT = '8018'
$env:TRADEFORGE_E2E_UI_PORT = '4198'
$guard = Join-Path $root 'guard'
New-Item -ItemType Directory -Path $guard -Force | Out-Null
'import sys; sys.modules["MetaTrader5"] = None' | Set-Content "$guard/sitecustomize.py" -Encoding ascii
$env:PYTHONPATH = "$guard;$PWD"
& $python -c "import sys; assert 'MetaTrader5' in sys.modules and sys.modules['MetaTrader5'] is None"
```

Choose unused local ports if necessary. Keep the guard active for child interpreters. Test-only controlled adapters may replace it. Never install a real terminal connection for this run.

## 3. Run the consolidated suite

When previously approved pinned T10 inputs are available, set TRADEFORGE_T10_SOURCE_STORAGE to their read-only root before pytest. Otherwise report the two skips. The POSIX FIFO test may be skipped on Windows. Explain every other skip.

```powershell
& $python -m pytest -q -rs --tb=short "--junitxml=$evidence/backend.xml"
& $python scripts/verify_recording_engine.py
Set-Location frontend
npm.cmd ci
node node_modules/@playwright/test/cli.js install chromium
npm.cmd test
npm.cmd run build
npm.cmd run e2e -- --retries=0
foreach ($suite in 'recording','availability','receipt','playback','bookmarks','recorded-clock','mt5-clock') {
    npx.cmd playwright test --config "playwright.$suite.config.ts" --retries=0
    if ($LASTEXITCODE -ne 0) { Write-Warning "$suite failed with exit $LASTEXITCODE" }
}
Set-Location ..
git status --porcelain=v1
git ls-remote origin "refs/heads/$branch"
```

Preserve Playwright evidence after each suite before starting the next. Run the existing paired replay and Midnight verification helpers under the previously approved read-only fixture protocol when inputs are available. Report unavailable prerequisites. Do not expand timeouts, skip failed cases or silently retry. Keep the initial result of any failed test, even if a diagnostic run passes.

### Recorder race and paired replay recheck

After saving the first recorder result, run two more passes in a single worker with a separate output directory. The preview case deliberately leaves an older recording on screen while the next start is pending. Require both symbols in the new recording, a matching stopped export ID, and unchanged JSONL after switching sides and symbols. Report the repeats separately.

```powershell
Push-Location frontend
try {
    npx.cmd playwright test --config playwright.recording.config.ts --workers=1 --retries=0 --repeat-each=2 "--output=$evidence/recorder-repeats"
    if ($LASTEXITCODE -ne 0) { throw 'Recorder repeat failed' }
} finally { Pop-Location }
```

For paired replay, set `TRADEFORGE_COMPARISON_SOURCE_DIR` to the approved read-only research directory containing `tradeforge.sqlite3` and the pinned November 13, 2026 EURUSD and GBPUSD M5 partitions under `market`. Keep application storage isolated. From the worktree root, use the external venv from step 1 for both capture and reopen. No worktree venv or junction is needed.

```powershell
if (-not $env:TRADEFORGE_COMPARISON_SOURCE_DIR) { throw 'Missing paired replay source' }
& $python scripts/verify_paired_snapshot_restart.py
if ($LASTEXITCODE -ne 0) { throw 'Paired restart failed' }
```

## 4. Review the evidence

- The full backend run must include test_recording_engine, test_recording_candles, test_recording_leases, test_dense_recording, test_recorder_worker, test_tick_recording and test_quote_recording. Inspect the lease rollback, worker termination, source retry, empty-minute, long-pause, equal-millisecond and late-revision assertions.
- The standalone verifier uses a disposable database, eight symbols including one quiet symbol, 39,692 ticks and 122 late additions. It compares six timeframes at seven positions against the exported raw rows in each of two fresh Python processes. Require 42 snapshots per process and matching recording ID, export SHA-256 and frame SHA-256 across restart. The hashes can differ between independent runs.
- Verify the controlled browser flow from Data Library to Market Terminal. Watch both symbols update, stop, rewind to zero, advance one tick, play, pause, switch price side and timeframe, archive and reopen after reload. Verify the same source bytes and no writes to execution or strategy records.
- Check that a single gap and pause read “1 empty range” and “1 pause over 60s”. Zero and multiple counts must remain plural.
- Check the UTC schedule remains disabled by default, stale edits return 409, a busy recorder is preserved and a due minute can be claimed only once across restart. Only use controlled adapters in disposable storage. Verify age-based archival preserves the original and checksum failure refuses download.
- Check default replay, blind review, saved selection, pane synchronization, drawings, receipts and chart cutoffs. If the exact-color drawing assertion in archive-replay.spec.ts fails, compare the same test against the merge base and report both results with screenshots. Keep the original failure visible.
- Confirm both test ports are free at the end. Compare original checkout status before and after, verify the remote SHA again and record any untracked or changed inputs. No commits or pushes.

## 5. Return one verification report

Return PASS, FAIL or BLOCKED with the exact tested SHA and remote SHA, OS and versions, command table, non-overlapping test counts, skip reasons, performance observations, before and after hashes, screenshots, logs, failure details and data-integrity findings. Separate offline results from the unrun demo check. Retain the evidence directory outside the worktree.
