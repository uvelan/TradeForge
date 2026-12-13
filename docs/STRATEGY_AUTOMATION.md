# Strategy automation for tick recordings

TradeForge can evaluate a saved strategy against a growing or finished MT5 tick recording. This is an offline-capable research workflow. It never starts a broker terminal, sends orders or certifies an executable price. Automatic monitoring starts disabled.

## Operator guide

1. In **Market Terminal → Recordings**, choose a tick session with an established feed. Open **Strategy automation**. A sampled quote log cannot supply the required history.
2. Choose a ready Strategy Builder version. **Save M1 gap example** creates a separate example in the saved strategy catalog. Each click creates a new strategy. The example studies a fixed long intent on partial close mitigation of a gap of either direction. Its full-depth invalidation is the producer's FULLY_MITIGATED state. A close beyond the opposite boundary can instead retire the producer family as INVALIDATED. The saved rules can then wait until expiry without qualifying. This example has no demonstrated trading edge.
3. Read the binding summary. Supported definitions use schema 2, historical simulation, MT5 saved BID instruments with zero modeled delay, EURUSD or GBPUSD, and M1 or M5. The binding uses the saved instrument settings with a separate tick input adapter. No archived dataset is created. Strict arrivals, Midnight, native reference history and missing peer symbols are unsupported. The optional London CISD v1 filter requires EURUSD primary, GBPUSD comparison, primary M1 intent and a directional match at the identical decision close. It uses the existing London window, period 2, tolerance 0.5 bps and one confirmation bar.
4. Choose **Monitor recording** for a running session or **Scan recording** for a finished one. A repeated start returns the same run for the binding and mode. Pause retains the checkpoint. Resume continues from it. Retry reprocesses an error from the last commit. Stop ends that run permanently. Inspect the reason for a blocked run and choose a compatible binding.
5. **Monitor future recordings** opts into one saved revision for new matching tick sessions, including scheduled starts. This never starts a recording. A different feed blocks execution. Recovery children are separate sessions and require manual selection. **Disable future starts** leaves existing runs intact. Editing the strategy keeps the old revision pinned until you replace the monitor. Archiving the strategy prevents future automatic starts.
6. Filter run history by session, version and source. Filter closes by outcome. Select a close to see the rule phases, invalidation, reason, source evidence and frozen definition. Download the evidence JSON for independent review. **Replay decision** opens the first confirming read and lets you rewind within that snapshot. Reopen the same decision after reload to recover the same bound.
7. **Pass with reason** writes a journal entry. A qualified close also offers an editable hypothesis and risk assumptions. Enter equity, pip value per lot, outstanding risk and session loss, including explicit zeroes when appropriate. **Calculate risk** uses a fixed pip stop, reward multiple, the strategy's instrument and account caps and the existing position sizer. The session cap reserves outstanding exposure plus the new risk. The BID close is indicative for a market intent. A stop or limit intent requires a fixed BID level. No fill, fee or slippage is inferred.
8. Review the draft and explicitly **Save research plan** with a reason. Changing sizing inputs requires recalculation. A pass and a plan are mutually exclusive across both modes. Plans retain an immutable decision reference and appear in the trade log and journal. Paper actions, manual realized P&L and revisions are blocked for this origin. The existing explicit, eligible EURUSD BI5 paper workflow remains separate.
9. When a monitor completes, choose **Scan same version**. Compare equal, unpaired and different closes, including the first differing rule set. Require both runs complete, zero unpaired and zero different, and a nonzero number of equal closes before claiming parity. Compare peak evaluator time separately from publication time and broker availability.

## Data and failure semantics

- The worker uses the original successful read or recovery window reaching each UTC minute close plus the recorder overlap. The sequence is inclusive and the end time exclusive. Empty reads may advance the end without adding a tick. The final minute can remain unconfirmed. A snapshot includes the confirming read. Only completed candles through the decision close enter the strategy.
- The worker reads sealed ticks under a database snapshot, caches M1 aggregates per run and evaluates bounded prefixes outside the write transaction. Missing minutes, partial starts or unavailable market intervals restart warm-up. Observed minutes establish neither complete tick coverage nor true cross-symbol arrival order. The source is MT5_TICK_RECORDING, with modeled nominal closes and a separate recording simulation authority. The plan knowledge boundary is the later of the confirming read's end and commit timestamp.
- Each batch covers up to six closes. Rule evaluation reuses the canonical producer graph, timing validation and resource limits. Prefix recomputation can be expensive for a long or dense recording. Each decision is capped at 256 KiB. A resource error stops publication for that batch. Checkpoint, cached minutes, decision digests and publication links commit together using a generation check. Multiple workers can compute the same prefix. Only one can publish it.
- Phase evidence and bounds are hashed independently of the run mode, processing duration and review. Query the decision API for the definition and current resolution. Keep exported evidence local because it may include notes and account assumptions. This is a local, single-user worker and journal.

## Upgrade and rollback

Stop the app and take a consistent backup of application storage including the journal and SQLite database. Use SQLite backup or copy only after clean shutdown. Initialization adds automation policies, runs, minutes, decisions, steps, resolutions, indexes and immutability triggers. No backfill or automatic activation occurs. Existing alert watches and Midnight references remain separate.

Disable future starts and stop active runs before rollback. Preserve a copy of post-upgrade evidence. Restore the pre-upgrade snapshot alongside the previous build in a separate directory. Older code does not recognize recording plan restrictions. Do not use the old build against a database containing automation plans. Restoring an older snapshot omits later journal entries and other edits.

## Independent Windows verification

Use a clean detached worktree at the exact PR head with full Git history. The SMT authority regression reads the original storage implementation from commit a632a002d82162a50079c188aba1a5e507ccc2c4. Record the remote SHA before and after testing. Confirm the merge base against the PR. Follow [local verification](LOCAL_VERIFICATION.md) for the isolated Python 3.13 environment, locked dependencies, Node 24 and Chromium. Supply approved read-only inputs for TRADEFORGE_T10_SOURCE_STORAGE, TRADEFORGE_COMPARISON_SOURCE_DIR and TRADEFORGE_MIDNIGHT_QUOTES. Preserve source inventories and keep application storage disposable.

Run the full suite once with two jobs from the worktree root.

```powershell
$base = '6073d285b5dfa5012940def7f2a8f6063b35c6dc'
git diff --check "$base...HEAD"
if ($LASTEXITCODE) { throw 'Diff check failed' }
python scripts/verify_changes.py --base $base --full --jobs 2
if ($LASTEXITCODE) { throw 'Inspect the verification report' }
```

The full run includes test_automation.py, the two-process restart case, the controlled automation browser journey and prior paper regressions. Confirm zero retries and no unexpected skips. Preserve report.json, logs, XML and any screenshots or traces. Check the qualified setup, invalidation, missing M1, duplicate suppression, version edit, feed mismatch, rollback, restart, 320-pixel view and refusal of paper action from a recording. Use disposable synthetic recordings only. Do not open MT5, change accounts, inspect GitHub Actions, edit files, push or merge. Report any missing source as blocked. A synthetic pass cannot certify broker freshness, a real London signal or trading profitability.
