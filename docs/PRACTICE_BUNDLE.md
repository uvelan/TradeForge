# Offline Forex practice

This batch includes [forward review](FORWARD_REVIEW.md), an offline learning coach and an isolated broker simulator. The only trade data read by the coach is the journal link and note for selected forward deviations. All questions and simulator quotes are synthetic. No broker account, market connection, AI service or operating system task is required.

## From a paper review to practice

1. In **Market Terminal → Paper trading → Forward review**, verify completed accounts, expand a close and save a deviation with a concrete lesson. You can also start the coach with no paper history.
2. Open **Learning Journal → Open coach**. The independent blind SMT drill remains available above the coach. The historical decision link opens practice on eligible saved decisions.
3. Choose one of 11 process steps. Read the evidence, pick one of two answers and record at least 10 characters of reasoning plus confidence before checking the answer. English narration appears when the browser reports a local English voice. It reads the practice question and options only.
4. Optionally link one of the 20 most recent current forward deviations. Correcting a deviation to a different verdict removes it from new selections. Earlier attempts retain the original journal ID. An outdated selection or prompt requires a refresh.
5. Compare the feedback with your reasoning and open the R entry. Only the selected answer is scored. Two cases per step alternate and the option order rotates. Prior answers remain available in paginated attempt history. These levels record practice progress rather than independent assessment of skill.
6. A miss resets the level and sets a ten-minute review. A correct answer when due advances one level and schedules 1, 3, 7, 14 or 30 days from submission. Further successful reviews at level five retain the 30-day interval. Early correct practice counts toward history only. Due items take priority over new objectives, followed by the earliest upcoming review. Dates use UTC. No background notification is scheduled.

## Broker simulation

Open **Market Terminal → Paper trading → Broker simulation**. Use EURUSD or GBPUSD and select a side, quantity in base units and one of 17 scenarios. Every exercise uses a fresh fixed account and clock. There is no terminal adapter. The scenario controls fictional market conditions. It cannot set connection details, risk caps or execution permissions.

- With EURUSD BUY, 3,000 units and Two fills, expect an acknowledgement, 1,000 units and then 2,000 units at 1.08020. SELL uses 1.08000. A cancellation after the first fill retains 1,000 filled and 2,000 unfilled. Split scenarios require at least 2,000 requested units.
- The valid grid is 1,000–100,000 units in steps of 1,000. An off-grid request, stale or future quote, excessive spread, price deviation, closure, disconnect, emergency disable, high exposure, daily loss cap, busy account, unknown mode or currency mismatch blocks acknowledgement. A simulated venue rejection can occur after a successful risk check.
- Expand **Risk evidence and limits** for the exact fixed settings. Exposure is modeled as USD notional. No P&L, financing, depth, latency or portfolio carry between exercises is modeled. Use Forward testing for position accounting.
- Replay recomputes the events and verifies the saved digest. Exercise IDs scope the evidence. Two independent runs can have identical quantities and different IDs. Reusing a request ID for a different input is rejected.

## Recovery and verification

Startup adds immutable coach_attempts and broker_exercises tables alongside forward_lessons. A coach attempt and journal record commit together. If Markdown regeneration fails, retry the identical request to regenerate it. Back up the profile before upgrade. To restore a pre-upgrade snapshot, stop both services, retain the new profile separately and follow [the restore procedure](FOREX_LAB.md#backup-recovery-and-rollback).

Use the same Git head for Linux and Windows. Run the offline automated suite on Linux first. Keep failures and environmental blocks visible. Linux without the original archives cannot certify the two T10 cases, paired restart or recorded Midnight. Do not replace these sources with generated prices.

### Single Windows Codex handoff

Follow the [Windows setup](MARKET_DATA_WINDOWS.md) and [local verifier](LOCAL_VERIFICATION.md) on a clean detached full-history worktree. Confirm the reported candidate equals the PR and branch head before and after verification and that the merged #72 baseline is an ancestor. Keep the original checkout and its changes intact. Use disposable storage, locked dependencies, pinned Playwright Chromium, the offline MT5 guard and all three original read-only inputs. Inventory the source files before and after.

Run this once for the whole batch. The command in the forward review guide covers the same cycle.

```powershell
python scripts/verify_changes.py --base 3e29dc8d0fadcfc0483e6f4b3aec373da31f47cf --full --jobs 2
$verificationExit = $LASTEXITCODE
```

Check the forward review guide's accounting and restart cases plus test_practice_bundle.py, test_broker_contracts.py, test_learning_drill.py, practice-bundle.spec.ts and learning-drill.spec.ts. Inspect the correction history, linked deviations, account isolation, schedule boundaries, failed saves, replay receipts, mobile layouts and all prior regressions. Keep logs, report.json, XML, first failure artifacts, source inventories, port release and worker cleanup. No retries, extended timeouts, live broker access, GitHub Actions inspection, code edits, commits, pushes or merges. Require all 14 jobs, exit zero and only the Windows POSIX FIFO skip for PASS. Report failures as FAIL and missing evidence as BLOCKED.
