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

## Linux research workflow

1. In **Data Library → Download historical Dukascopy ticks**, choose EURUSD, GBPUSD, USDJPY or XAUUSD and a completed UTC hour. Submitting contacts the fixed public archive host over HTTPS. Review the SHA-256, tick count and incomplete M5 bars. A repeated identical import reuses the pinned dataset. Conflicting files are rejected. Empty or missing hours stay missing. An hour can have uncovered minutes even if all existing bars are complete. No local download time is substituted for a market receipt timestamp.
2. In **Strategy Builder**, choose the saved EURUSD M1 gap retest with fixed LONG or SHORT intent. Both test the first partial close mitigation of either gap direction. Save a version before evaluation. These are research hypotheses. Historical Dukascopy inputs do not satisfy a strict recorded-arrival gate.
3. In the recording signal monitor, choose the price side and direction. The inside-bar rule requires a strictly nested middle range and a third close beyond the first range. The retest requires a breakout close, a touch without reaching the opposite boundary, and another close beyond the breakout level. The sweep rule requires a one-sided sweep with the middle close inside and then a close beyond the opposite boundary. Alerts never submit orders.
4. In **Forward review**, select up to 12 compatible, nonoverlapping finished flat sessions. Open **Execution costs and session comparison**. Midpoint P&L less the half-spread on each fill, signed slippage and fees must reconcile to net. The export uses integer half cents for midpoint P&L and spread. Other dollar values use cents. Receipt delays count each fill and can include polling. They cannot measure broker execution latency. When at least two sessions are selected, the second period includes the extra session for odd counts. Empty periods have no expectancy. This descriptive comparison does not constitute out-of-sample validation.
5. Under **Stress test this exit**, delay exit requests by up to 60,000 milliseconds of market time. Requests share one capacity per recorded tick in arrival order. Adverse quote shift affects triggers. Impact increases with cumulative capacity consumed on that tick, rounding up to a whole point. New requests never borrow an earlier request's fill time. Unfilled units at the original cutoff prevent a net estimate. A neutral scenario retains the original V1 evidence format. The three additional controls select V2 when nonzero.
6. In **Learning Journal**, review recent errors and reopen the most recent missed answer. Due topics take priority over new material. Among due topics, consecutive misses and then high-confidence errors over the last ten attempts take priority.

## Linux verification

The Linux workflow runs the backend, build and restart checks, two default browser shards, recorder journeys and specialist replay suites. The build job also checks controlled Midnight creation, reopening after restart, manifest rejection, launcher isolation and backup restoration. Each job uses temporary profiles with MT5 disabled. Download tests use intercepted responses. Live network availability, actual broker fills and trading returns are outside this scope.

To run the repository suites locally after installation, from a clean checkout with the same virtual environment active, run

```bash
(cd frontend && npx playwright install --with-deps chromium)
python scripts/verify_changes.py --linux --jobs 2
```

The runner writes an incremental report after every job. The two T10 numerical cases require the original private storage. The original paired restart and Midnight archive journeys are also outside this fixture scope. The separate `--full` mode continues to require all three verified source directories. Synthetic and public inputs cannot prove parity with those archives.
