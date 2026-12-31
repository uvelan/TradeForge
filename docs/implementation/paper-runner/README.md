# Isolated paper controller rehearsal

This explicit opt-in exercises a **synthetic** NSE and BSE session through the one-share ledger and its existing price, exposure, cost and protection checks. The simulated clock is fixed. The process clock timestamps health and checkpoints. A settled fixture is never a forward result, an active feed check or permission to trade.

The only binding is SYNTHETIC version 1, with enabled and order authority both false. The expected manifest digest covers the campaign identity, external profile path, original heartbeat clock, revision and binding. There is no broker or operating-profile option. Keep the existing campaign unchanged. Do not point this controller at any existing journal.

## Prepare a disposable Windows run

Use a clean checkout of the approved revision and a separate 64-bit Python 3.13 environment with the public dependencies installed. Run from the repository root in PowerShell. Confirm the revision independently before creating the new profile. Preserve the printed pin outside that profile. Each launch or resume requires the original pin.

```powershell
$revision = git rev-parse HEAD
$folder = Join-Path ([System.IO.Path]::GetTempPath()) ("paper-fixture-" + [guid]::NewGuid().ToString("N"))
$pin = python -B -m scripts.paper_controller init $folder $revision
if ($LASTEXITCODE -ne 0) { throw "Profile creation failed" }
$pin
python -B -m scripts.paper_controller start $folder $pin
if ($LASTEXITCODE -ne 0) { throw "Check ownership and status before taking further action" }
python -B -m scripts.paper_controller status $folder $pin
```

The launcher exits after the supervisor acknowledges the actual worker identity, epoch and committed sequence. Save both process IDs. Close the launcher shell and verify continued sequence advancement in a fresh shell using the same checkout, interpreter, folder and pin. A virtual environment launcher PID may differ from the actual Python PID. Each supervisor holds a unique generation lock. An old acknowledgment cannot authorize admissions during takeover. A current diagnostic heartbeat by itself is insufficient for health. STARTING, PROTECT_ONLY and STOPPED remain unhealthy even when observed. A second start while the supervisor is active must fail. For foreground diagnostics, use `serve` instead of `start` on a separate fresh profile.

The first READY record is sequence zero. The STARTING record precedes synthetic quote events. Verify matching campaign, revision, epoch, source, process IDs and timestamps, then inspect each book independently. The fixed sequence scans, simulates an entry and exercises a due exit including the ledger's fee calculation. A missing quote or a fault can veto entry. The worker never replays a missed entry. After settlement the controller continues checkpointing until stopped. Heartbeats do not repeat the final quote as fresh exchange data. Expired authorization leaves exchange-open state unknown. A due exit without an executable bid is reported as DUE_UNPRICED. Keep rehearsals short and monitor disk space.

## Read-only presentation

In a separate disposable UI and API test environment only, configure the loopback API process with the same synthetic profile and pin. Scope the variables to that process. Keep them away from the operating profile, browser URL, permanent shell settings and public logs.

```powershell
$env:TRADEFORGE_REHEARSAL_DIR = $folder
$env:TRADEFORGE_REHEARSAL_PIN = $pin
```

Build the frontend first with `npm ci` and `npm run build` inside `frontend`. From the checkout root run `python -B -m uvicorn scripts.paper_viewer:app --host 127.0.0.1 --port 18487`. This dedicated read-only viewer has no terminal lifespan, provider setup or account routes. It rejects overlap with configured storage directories. Visit `http://127.0.0.1:18487/?paper-rehearsal` and compare `GET /api/paper-rehearsal` against the local controller at the same checkpoint. Confirm SYNTHETIC, the expected revision, venue-level fills, settlements and open exposure. The endpoint is disabled without both variables. Remove the variables from the test shell when finished.

```powershell
Remove-Item Env:TRADEFORGE_REHEARSAL_DIR
Remove-Item Env:TRADEFORGE_REHEARSAL_PIN
```

## Completed synthetic windows

For a disposable run spanning a full 24 hours, seal a completed window from the checkout root. Require a verified checkpoint at or after the boundary. The command refuses an unconfirmed cutoff. Use a one-based window number.

```powershell
python -B -m scripts.paper_controller publish-window $folder $pin --number 1
```

The publisher serializes writes under a profile lock. It reconstructs the half-open interval from the original origin and emits a separate immutable receipt in the synthetic profile's .runtime directory. Identical retries return the original result. A conflict requires investigation. The heartbeat, operator stop and current health fields are unknown at a historical cutoff. Money is in paise. Drawdown uses settled results within this window only. Reported gains and losses are synthetic. An undefined ratio remains null.

## Stop and inspect

```powershell
python -B -m scripts.paper_controller stop $folder $pin
if ($LASTEXITCODE -ne 0) { throw "Check HALT and retry stop if publication acknowledgment is pending." }
python -B -m scripts.paper_controller status $folder $pin
```

The command durably writes HALT before attempting publication acknowledgment. Exit code 2 means the fence was persisted during contention. Check status and repeat stop until the in-flight publication is acknowledged. Other errors require immediate investigation. A successful stop request only closes admissions. Keep observing until phase STOPPED, both expected books are present, all obligations are reconciled, no pending or unpriced positions remain, and the locks are released. During PROTECT_ONLY preserve the worker and recording. Escalate unavailable or unverifiable state. Never clear a HALT or treat missing state as flat. After STOPPED, start must refuse the halted profile. A new rehearsal requires a fresh profile.

## Guarded recovery

For a non-halted interruption only, inspect the last durable record, identity, witness, exposure, clock and both owner locks. Require a matching clean revision and verified ownership. If worker and supervisor are both alive, do not restart. A lost supervisor may adopt the same verified, fresh worker. If both are gone, a replacement takes a fresh epoch and rejects pending entries. Keep exposure protected and escalate doubtful ownership or an unexplained discrepancy. When recovery is authorized, use the original profile and pin.

```powershell
python -B -m scripts.paper_controller status $folder $pin
# Only after the non-halted recovery checks above
python -B -m scripts.paper_controller start $folder $pin
python -B -m scripts.paper_controller status $folder $pin
```

### Offline witness inspection and repair

A missing or inconsistent witness blocks normal status. If a crash occurs after a durable checkpoint but before witness publication, use the following command only on the verified original profile with all owners absent. Preserve the full recovery set first.

```powershell
python -B -m scripts.paper_controller repair-witness $folder $pin
python -B -m scripts.paper_controller status $folder $pin
```

The command takes launcher, supervisor, worker and publication exclusion, checks all records and changes only the lagging witness. It does not launch, clear HALT, infer shutdown or modify the journal. A non-flat result returns code 2 with RECONCILE_EXPOSURE. Escalate immediately and preserve all evidence. Missing, conflicting or corrupt records require manual reconciliation. A successful repair alone never permits resumption.

The fenced recovery path can repair only a provable one-commit lag after validating the complete sequence and prior witness. A read fault, disk pressure, stale clock or unavailable native admission lock prevents new entries. Read retries are bounded, and a failed read never extends a health lease. An operating system or storage outage can still interrupt recording. Preserve the entire profile, record the gap and verify exposure before resuming. Do not switch to an older copy after a newer writer has committed.

## Storage decision and future bindings

Retain the isolated SQLite journal for this bounded rehearsal. The pulse and complete book checkpoint are the same transaction. The witness provides a separately published sequence and digest. Copy a stopped, consistent profile as one unit for recovery, including identity, witness, health and operator intent. A copied profile cannot run under a different path or pin. Test recovery first on synthetic data. The shared admission transaction uses the native writer database name in the isolated profile. It never opens the running desk.

Any future authorized read-only binding requires a separate reviewed implementation, a matching attested controller and source, a verified common admission lock with all existing writers, source and account eligibility, model and cost parity, fresh data checks, a reconciliation and restore drill, and an approved transition. No grant follows from this rehearsal.

```powershell
python -B -m pytest -q tests/test_paper_watchdog.py tests/test_paper_controller.py tests/v31/venues/test_india_protection.py
```
