# Reviewing forward paper trades

Open **Market Terminal → Paper trading → Forward review**. This workspace reads simulated forward accounts and writes review notes to the local learning journal. It cannot start a recorder, place an order or change a portfolio. Keep the original research database and committed tick windows available.

## Review a set of sessions

1. Finish a forward account and wait for all exposure to close. The selector lists the latest 50 finished accounts. Use **Older sessions** for earlier pages. **Refresh accounts** returns to the newest page. The current tab remembers selected account IDs across reloads.
2. Choose one to twelve accounts. Use matching pinned feeds, ordered symbols, strategy versions in priority order, account limits and costs. Keep operator-managed accounts separate from unattended accounts. Any operator command, including pause or emergency stop, marks an account as managed. The strategy grouping still identifies the actual entry origin.
3. Choose **Verify selection**. The server reads one SQLite snapshot, replays the original windows and verifies each step, event, ledger chain and final balance. Larger histories can take time. A missing or changed source, an active or unpriced account, a duplicate session, overlapping observation periods, incompatible settings or more than 2,000 closed trades blocks the whole report. Select fewer accounts if necessary. A single account over this limit remains available through Forward testing.
4. Check **Verified sessions** for completion status, halts, observation times, excluded late ticks, net results, closing cash and individual receipts. A flat interrupted or halted session can be reviewed. A frozen backtest comparison is shown separately when attached. The report does not pool historical backtest trades.
5. Review the cumulative closed-trade curve and group by instrument, direction, strategy version, exit reason or UTC closing day. Filter the trade list to losses or unreviewed entries. Open a trade to inspect each fill, the initial risk and the net result.
6. Record whether you followed the plan, deviated or remain uncertain. Add a lesson of 5–2,000 characters and optionally up to eight comma-separated tags. **Save to journal** creates an R entry linked to the run, close sequence and chain. **Append correction** preserves prior notes. Only the latest revision per trade contributes to tag counts. A stale correction is rejected. Copy unsaved text before refreshing. A file refresh error after SQLite commit reports the saved journal ID. Retry the same API payload or refresh the journal after correcting the file issue.
7. **Download review JSON** exports the displayed snapshot, including personal notes, receipts, fills and settings. Keep it private. Reverify after a reload or a change by another tab. Compare the server evidence digest between runs with the same selection. It covers the reconstructed report independently of notes and tag counts. It is neither a signature nor a checksum of the downloaded file.

## Reading the numbers

- Each account starts with its own capital. Sum net results without compounding. The curve starts at zero and follows closing sequence within chronologically ordered sessions. Closed drawdown is the largest decline from a prior peak on this curve. For intratrade equity drawdown use the individual account.
- An entry and all reductions through its final close form one trade. Sum gross exit amounts and deduct each fill fee once. Spread and modeled slippage are embedded in fill prices. The final cumulative trade net must equal this amount. All money amounts in the JSON are USD cents. Prices are integer points of 0.00001 USD.
- Expectancy is mean net per closed trade. Each R multiple uses the initial filled risk including modeled costs. Mean R uses unrounded multiples. Profit factor divides total positive net by absolute negative net. A missing denominator displays a dash. A flat trade ends a loss streak.
- The sample warning below 30 closes is descriptive. Selecting sessions after seeing results can bias comparisons. Historical simulations cannot establish future returns or live execution quality.

## Storage and rollback

Startup adds the append-only forward_lessons table to the research database. A journal entry and its review link commit in the same transaction. The Markdown journal is regenerated after commit. Existing forward steps and events retain their format. Back up the entire profile before upgrade. To roll back, stop both services, retain a copy of the upgraded profile, and restore the prior application and matching backup per [Forex Lab recovery](FOREX_LAB.md#backup-recovery-and-rollback). A pre-upgrade backup excludes subsequent journal entries.

## Windows Codex verification

Use the exact PR head in a clean full-history detached worktree. Verify remote PR and branch SHAs before and after, baseline ancestry, clean status and diff whitespace. Follow [local verification](LOCAL_VERIFICATION.md) and [Windows setup](MARKET_DATA_WINDOWS.md). Preserve existing checkout edits. Use locked dependencies, pinned Chromium, the offline MT5 guard, disposable working storage and the three original approved read-only sources. Fingerprint sources before and after.

Run one consolidated cycle from the worktree root with the venv active.

```powershell
python scripts/verify_changes.py --base 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf --full --jobs 2
$verificationExit = $LASTEXITCODE
```

Inspect test_forward_review.py and forward-review.spec.ts in the resulting XML and logs. Confirm partial exits count once, the two-session fixture has +1,000 and −1,500 cents with 1,500 cents of closed drawdown, and the browser fixture has one 50,000-unit trade with −1,000 cents and −0.2 R. Check automated baseline separation, stale notes, simultaneous saves, rollback, new-process evidence equality, export, reload, mobile layout and all existing regressions. Preserve first failures and the original report, logs, screenshots, XML, inventories and cleanup results. No retries, timeout changes, broker access, code edits, commits, pushes, merges or GitHub Actions inspection. Report PASS only for 14 successful jobs, exit zero, the single expected POSIX-only FIFO skip, matching revisions, unchanged inputs and clean worker and port shutdown. Report FAIL for failures and BLOCKED for missing prerequisites or incomplete evidence.
