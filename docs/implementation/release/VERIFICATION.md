# Reviewing the Windows comparison

The Windows `verify` job remains the release check. Keep the same eligibility, full 13-job public suite and existing timeout for a qualifying pull request. A comparison adds evidence and cost. It does not grant permission to skip the control or to change branch protection.

## Select the work

| Trigger | Expected result |
|---|---|
| Same-repository `feat/TF-V31-*` PR into main | Extended verification on open, synchronization or reopen |
| Same PR with `windows-parity` | Extended control plus 12 Windows producers and the parity check |
| Same PR with `market-load` | Separate Linux run of all offline load workloads |
| Fork or unrelated PR source | No opt-in Windows or market-load jobs |
| Push to either named connected-market integration branch | Existing short verification, push regression matrix and offline load |
| Windows dispatch | Short verification by default. Select `extended` for the full control. Select `compare` on a qualifying feature branch to include the paired run |

Apply opt-in labels **before** synchronization. Label edits alone do not request a comparison. Avoid incidental pushes during a trial. Each comparison is keyed to its run and costs additional runner time. Remove the opt-in labels before further routine pushes. A partial rerun, cancellation or failed producer cannot qualify as a pair. Repeat the whole workflow in one attempt if needed.

### Repeat a pair on the same revision

For an additional trial, the repository owner can put `<!-- windows-repeat:FULL_HEAD_SHA -->` in the PR description, replacing the placeholder with the current 40-character head. Apply or reapply `windows-parity` once per requested trial. Remove the marker when done. Only a label addition by the owner on the eligible same-repository branch with the matching marker calls the original workflow. Other label changes do not schedule a runner. This path preserves the pull request context, extended control and comparison selection. Each repetition costs a full Windows run.

Keep the original required run. For each extra run verify the caller and called workflow at the reviewed revision, the exact `repeat / ` prefix on all 14 job names, identical merge tree and separate run ID, attempt and artifacts. Record the verified caller path `.github/workflows/windows-repeat.yml` and all raw job names on the trial. Leave the caller unset for the original verification. A skipped caller supplies no evidence.

## Reconcile a pair

1. Record the reviewed head, base, Actions merge commit and Git tree. For a PR, the tested merge commit can differ from the submitted head. Check parents and tree. Reject stale results after a base or source change.
2. Require the control and all 12 producers on Windows 2025. The six backend shards partition whole modules. Three Playwright shards cover the default browser set. Recording, replay and smoke provide the remaining contracts. Each job uses its own checkout, storage and evidence.
3. Match the run, attempt, checkout, tree and lock hashes inside every `trial.json`. Require identical `fixture_digest` values from control and smoke, including ordered session content, asset hashes and availability. Retain both full imports and report optional hours unavailable on only one runner. Reject different contents for a shared hour, different full digests with the same availability, or any fixed-cohort drift. See the [public fixture policy](../../revision5-verification.md#windows-public-fixtures). Retain the original JUnit, backend collection and outcome files, browser identities, process summaries and public preview evidence from the matching diagnostic artifacts. Download before the seven-day expiration. A missing file is a failure to establish parity.
4. Require identical test identities, no duplicates and exact skip reasons. Linux must run all four worker and restore cases excluded on Windows. Check the separate PostgreSQL suite. Public Windows skips cover two private archives and one POSIX FIFO case. Validate the archive cases privately.
5. Read `timing.json` from the same attempt. Report elapsed time from creation to final completion, individual queue delays, the longest producer duration including setup, and total runner minutes. Report the comparator separately because it waits for the control. Runner minutes are usage, not an invoice.

Compare at least three successful pairs on equivalent revisions and the same runner class. Report medians and outliers. The speed target is 20–30 minutes including setup. Retain the serial check if coverage, speed, queue behavior, resource cost or required status identity remains unresolved. Any proposed switch requires separate evidence that a missing producer blocks the protected status.

## Private acceptance

Use an authorized isolated Windows verification profile from the [installation guide](../environment/README.md) with the locked browser installed. Start from a clean checkout with a separately confirmed full review SHA. The T10 storage, comparison source and original Midnight quotes must be distinct approved read-only snapshots. Keep the three source variables, evidence and storage outside Git, public CI and any operating profile.

```powershell
if ($env:CANDIDATE_SHA -notmatch '^[0-9a-f]{40}$' -or $env:CANDIDATE_SHA -ne (git rev-parse HEAD)) { throw 'Revision mismatch' }
if (-not $env:TF_EVIDENCE -or -not (Test-Path -LiteralPath $env:TF_EVIDENCE -PathType Container)) { throw 'Missing isolated evidence parent' }
$destination = Join-Path $env:TF_EVIDENCE ([guid]::NewGuid().ToString('N'))
python -B -m scripts.private_markets --expected-sha "$env:CANDIDATE_SHA" --out "$destination"
if ($LASTEXITCODE) { throw 'Private acceptance failed' }
```

Require matching revision, overall PASS, individual backend, paired and Midnight passes and unchanged final inventories. Record only aggregate results outside the private evidence location. A replay or fixture pass provides no evidence of forward trading, data authorization or order permission.

## Release record

Store the completed record outside the repository. Link the sanitized results to the PR. Keep source paths, private artifacts, account details and runtime profiles local.

| Evidence | Required record |
|---|---|
| Revision | Review base, head, tested merge SHA, both parents, tree and dependency lock hashes |
| Hosted | Run IDs and attempts for Linux, Windows, research and full market load. Include every skipped or excluded check and the evidence replacing it |
| Offline | Private verdict by suite, unchanged source inventories, public historical and streaming outcome comparison and fixture digests |
| Recovery | [Controller rehearsal](../paper-runner/README.md), duplicate owner rejection, checkpoint, restored witness, HALT, flat books, browser and API agreement |
| Review | Finding IDs, reproductions, fixes, regression checks, independent recheck on the frozen head and explicit risk comparison |
| Decision | Windows scheduling decision, residual risks and merge approval. Record campaign state separately |
| After merge | Actual PR merge SHA, reviewed tree comparison, ancestry in refreshed main, post-merge CI, independent review and isolated smoke result |

Recheck the PR head and main immediately before merge. Reopen affected checks and review if either changed. Inspect the actual merge commit, even if main has moved. Stop release on any unexplained difference. Keep the operating checkout and its state intact. Roll back code through a reviewed revert with fresh checks. Never restore earlier data over a journal that has accepted later events.
