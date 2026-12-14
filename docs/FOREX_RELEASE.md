# Offline Forex workflows

This release combines [forward review](FORWARD_REVIEW.md), the [learning coach and broker simulator](PRACTICE_BUNDLE.md) and the tools below. Use a separate practice profile. A passing simulation says nothing about live fill quality, profitability or a broker's current feed.

## Practice and research

1. In the plan editor, select **Assess draft**. Check sizing, gross break-even rate, missing evidence and duplicated reasoning. The local rules compare model, symbol, direction, session and timeframe against up to 500 earlier completed outcomes. Paper-event trades are excluded. The cutoff respects linked evidence and excludes results at the cutoff. The mean is withheld below three matches. The assessment neither saves the plan nor submits an order.
2. In **Market Terminal → Recordings**, select a tick session and open **Tick quality**. Recheck after further capture. Inspect overlap, recovery, late ticks, negative delays and gaps over 30 seconds. A quiet market can also produce gaps. Receipt delay includes polling. Recording order alone cannot prove market completeness or strict arrival order.
3. In **Learning Journal → Recorded chart drill**, choose a finished recording, instrument and offset with seven complete M1 intervals plus the overlap interval. Classify the sixth bid close relative to the preceding five highs and lows. An equal boundary counts as inside. Save the reasoning to reveal feedback and the following minute. A missing observation stays missing. Reopening shows the saved answer and its journal link.
4. In recorded tick replay, try M2, M3 and M10. The recording monitor can check a single-sided sweep that closes inside the preceding range or an opposite body strictly engulfing the previous body. Missing bars break continuity. These recording tools do not expand eligible strategy graph inputs.
5. In the arrival review select **Scan exact-bar SMT** with distinct instruments, the same feed, compatible frozen MT5 manifests and no modeled delay. Both streams must pass the recorded-arrival gate at the selected cutoff. The scan uses a two-bar pivot period, one confirmation bar and zero alignment tolerance. A failure to prove eligibility is separate from zero signals.
6. For a saved Midnight strategy, select a historical batch of up to 31 past New York dates and GBPUSD, AUDUSD or both. Only scheduled dates are evaluated. Check source kind, version, pin and saved session IDs. The batch reuses the historical evaluator. Completed sessions may remain saved if a later session fails. Fixture runs remain synthetic.

## Paper execution

For an open historical position while paused, or an operable forward position, expand **Tighten protection**. Keep both levels on their correct sides of the current executable price. At least one must move inward. A request is pending until a later eligible quote. A stale queued tick cannot apply the request. A trailing stop that has already improved is preserved.

In **Paper trading → Forward review**, verify a completed flat account and expand a closed trade. Open **Stress test this exit**. The entry, entry fee and time of the original last exit are fixed. Change capacity per tick, additional exit slippage and fees, rollover minute and signed financing in cents per standard lot. Positive financing is a charge. Break-even and trailing changes take effect on a subsequent observation. The study uses original exit quantities as triggers alongside the simulated stop and target. Excursions use post-entry executable quotes. An unfilled remainder at the cutoff produces UNPRICED and suppresses net and delta. Reproduce a saved digest to check the calculation against the ledger. This never edits the account.

## Optional local launcher

Use a dedicated 64-bit Python 3.13 virtual environment, Node 24 and npm. Stop the standalone API and UI first. Use the default storage layout or point TRADEFORGE_STORAGE to a dedicated directory with research underneath it. Run from the repository root.

```powershell
python -m scripts.terminal install
python -m scripts.terminal check
python -m scripts.terminal background
# Open http://127.0.0.1:4180/
python -m scripts.terminal stop
```

Install downloads locked dependencies and builds both UI entry points. Use start instead of background to keep the process in the foreground. The launcher serves both APIs and the built UI on loopback, disables MT5 imports and creates no system service. Stop uses the selected profile's control receipt. Keep the storage path stable. Stop all processes using the profile before maintenance, including any running on custom ports.

For an existing profile use upgrade in place of install. It creates a verified sibling backup before installing dependencies. Keep the old code and environment available. Run the following with the path printed by upgrade to test a disposable restore.

```powershell
python -m scripts.terminal restore-check "<backup-directory>"
```

Startup adds forward lessons, coach attempts, broker exercises, chart exercises, execution studies and lookup indexes. For rollback stop all services, keep the upgraded profile separately and use the [pre-upgrade restore procedure](FOREX_LAB.md#backup-recovery-and-rollback) with the matching old code. Never copy a live database or overwrite an active profile.

### Offline source selection

The single-process launcher marks its main HTML document before the UI starts. The separate development API and UI retain their existing behavior. A fresh offline session or an unavailable live selection offers Saved MT5, Saved Dukascopy and an explicit synthetic demo. The offline source preference is separate from the ordinary workspace preference. Choose only an archive you have imported. Live watchlist, streaming, discovery and new MT5 captures are disabled in this mode. Existing recordings and saved signals remain available. Direct provider requests still encounter the backend guard.

## One Windows verification

Follow the [combined handoff](PRACTICE_BUNDLE.md#single-windows-codex-handoff) once at the exact published PR head. Use the [runner input table](LOCAL_VERIFICATION.md#full-verification-and-evidence) for all three read-only directories. The full run already includes the earlier milestones. Do not repeat a run per feature.

```powershell
python scripts/verify_changes.py --base 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf --full --jobs 2
```

Retain the first result. Confirm the report includes test_forex_completion.py, test_terminal_launcher.py, test_forex_backup.py, forex-tools.spec.ts and forward-review.spec.ts. In a fresh disposable profile after the build, check background launch, both health routes (/api/health and /research/api/health), the catalog and graceful stop. Verify a disposable backup with restore-check. Do not install over the operational profile. Report the exact SHA, job results, skips, source inventory and cleanup. Keep live terminals, orders, GitHub Actions and merges out of this verification.

From the repository root, load the three approved persistent paths and run `python -m scripts.verification_sources` before the full cycle. After the production build, start the launcher using a new disposable profile. Run `node frontend/scripts/verify-offline-launcher.mjs` while it is listening, then stop the managed instance even if the smoke check fails. This check uses pinned Playwright against the actual loopback launcher. It fails on HTTP errors, browser exceptions, console errors and unexpected live MT5 requests. Keep its log separate from the consolidated result. Verify saved MT5 with an approved populated disposable catalog, never by pointing the launcher at the original or read-only verification snapshots.
