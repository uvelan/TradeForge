# Risk and automated paper trading

Open **Market Terminal → Paper trading**. This is an isolated historical USD account. It has no broker adapter, live routing, credentials or account access. Each account replays its own sealed window. The existing cash-only EURUSD plan ledger and MT5 recording studies keep their original restrictions. Nothing is enabled by default.

See [shared capital and reservations](PAPER_LEDGER.md) for the separate internal paper simulation and a worked example of after-cost reward and risk.

## Run a session

1. Import completed Dukascopy BI5 tick files through **Data Library → Import Dukascopy .bi5**. Confirm the instrument and UTC date against your source. The importer checks bytes and stored observations. It cannot attest that the provider delivered every tick or that the file was labelled correctly.
2. Choose **New session**, then select an imported window. Select EURUSD, GBPUSD or both. For two symbols, enter UTC bounds within their common coverage. Select a continuous FX window up to eight hours. The initial account uses the latest quote at or before the start for each symbol. Each symbol must also have a quote at or after the scheduled liquidation time. Any gap over 60 seconds, missing bound, calendar closure or failure to reconcile the original BI5 against the tick partition blocks creation. The source reader retains its 50-import and 500,000-quote limits per instrument.
3. Set the starting USD balance, maximum risk percentages, leverage, maximum entry spread, adverse slippage in points and commission per standard lot per side. These are illustrative simulation inputs. They stay fixed throughout the session.
4. Leave strategies empty for manual practice, or select up to four ready saved versions. **Save and select BI5 example** creates a separate M1 gap study in Strategy Builder. The example has a fixed long intent and has no established trading edge. Selection order breaks ties. Select **Create paper session** to freeze the tape, strategy definitions and limits. The clock starts paused.
5. For manual practice open **New paper order**. Select BUY or SELL and MARKET, LIMIT or STOP. Enter a protective stop and target distance, set expiry, and optionally specify break-even, trailing distance, one partial reduction and a time exit. Zero disables an optional exit. Review the risk, margin and indicative quantity. **Submit paper order** queues a request for a future executable observation. The order may be rejected, reduced in size, cancelled or expire.
6. Step by one, ten or sixty seconds. **Run to end** processes successive minutes on the local API even with the tab closed. **Pause replay** leaves the current orders in place. While paused, cancel a pending order or request a reduction or close. **Halt and flatten** cancels entries, stops new decisions and closes open positions on subsequent verified quotes. It is terminal for that session. A replay may finish before a pause arrives.
7. Inspect the event ledger by orders, fills, strategy decisions or risk events. Download individual evidence records. Each completed position contributes one paper-labelled journal review with net P&L and the originating decision or manual request. Review the portfolio ledger separately from actual trades and the existing plan paper ledger.
8. **Reconcile ledger** verifies the original BI5 sources again, replays every command, recalculates each decision and fill, and compares every checkpoint, event, journal link and closing balance. A reconciliation applies to the displayed revision only. Pause first for a stable result.

## Execution contract

- Instruments are USD-quoted EURUSD and GBPUSD. A price point is 0.00001 USD per unit, ten points are one pip, a standard lot is 100,000 base units and a sizing step is 1,000 units. Quantities are capped at 10 million units. The engine uses integer points and USD cents. Fees round up to a cent per execution, including each partial exit.
- The simulator allows one pending order or position per symbol. It sizes the largest whole step that fits the risk, exposure, daily loss, drawdown and margin budgets. It reserves risk on open positions. Pending orders compete for available capacity when touched. Sizing runs again at fill, with the submitted quantity as an upper bound. A strategy can tighten the per-order and portfolio caps. Outstanding risk includes a conservative allowance for the opening spread. Stops can be exceeded during gaps.
- UTC day loss is measured from equity at the last mark before the new day. Drawdown uses peak marked equity. The dashboard marks long positions at bid and shorts at ask. Cash includes booked gross P&L less paid fees. Margin is a simple USD notional divided by configured leverage. Daily loss, peak drawdown or negative free margin halt new entries. Each session has an independent balance and limits.
- A strategy sees only completed BID candles. A decision at a minute boundary runs before the quote stamped at that boundary. An entry requires a strictly later millisecond. For buys, comparisons and execution use ask. For sells they use bid. LIMIT accepts equal or better prices and caps adverse slippage at the limit. STOP becomes a market execution at first touch. Stops and targets are measured from the actual fill. Expiry is inclusive through the configured second. A quote outside the entry spread limit rejects the touched order. An exit still executes during a wide spread.
- At equal timestamps, symbol order then original source order provide deterministic simulation priority. This cannot establish actual cross-market arrival order. A protective stop or target has priority over time exits and manual reductions. Break-even moves the stop to entry before fees. Trailing stops tighten using favorable executable prices. A manual reduction replaces the planned partial exit. Remaining exposure closes at the first observation per instrument at or after the preselected end. Replay may advance slightly past that time to reach those observations.
- The simulator assumes full fills, observed spreads, zero delivery delay and configured costs. It omits queue depth, financing, swaps, conversion, market impact and broker-specific liquidation rules. No quote, balance or fill can be supplied by the browser.

## Strategy requirements and evidence

Choose schema 2 historical simulation strategies with Dukascopy saved BID inputs, zero modeled delay, the default forex weekly calendar and sufficient M1 or M5 warm-up. Set the strategy cost fields to zero so only portfolio costs apply. Supply fixed-pip protection, a reward multiple, expiry and risk caps. Price distances must fit the point grid and percentage caps must fit whole basis points. Fixed entry levels require a BID reference. The executable-side rule still governs the actual touch. Unsupported versions fail before activation. MT5 recordings, strict arrival evidence and Midnight use separate workflows.

Immutable session rows bind the source checksums, verified tape blocks, policy and strategy revisions. An append-only command stream and event ledger track each checkpoint. A generation check prevents duplicate publication across workers. Pause and halt may cross background clock steps but cannot pass another operator command. Retrying an identical command ID returns its original receipt. Conflicting reuse rejects. On process restart, running sessions resume from the last committed revision. A failed transaction leaves the previous revision intact. Resolve the cause and select **Retry checkpoint**. Preserve original imports for reconciliation.

## Windows verification and rollback

Use a clean detached worktree at the exact PR head with full Git history. Set up the locked dependencies and the three read-only input directories listed in [local verification](LOCAL_VERIFICATION.md). Use disposable application storage. Record the branch head before and after verification. Run one full cycle from the worktree root.

```powershell
$base = 'f483146734498451d5abde58d105bc51d4cbddde'
git diff --check "$base...HEAD"
if ($LASTEXITCODE) { throw 'Diff check failed' }
python scripts/verify_changes.py --base $base --full --jobs 2
if ($LASTEXITCODE) { throw 'Inspect the verification report' }
```

Review test_portfolio.py and portfolio.spec.ts in the results. Confirm long and short orders, threshold touch, gap loss, spread rejection, portfolio limits, margin, protective exits, duplicate commands, operator races, rollback, two-process recovery, evidence integrity, journal linkage, reload, narrow layout and unchanged earlier paper and automation workflows. Preserve the report, command logs, XML, traces and source inventories. Record missing data as blocked. Do not inspect hosted workflows, open a terminal connection, send orders, edit the checkout, push or merge.

Before upgrade, stop the local API and back up the database, journal and source storage consistently. Startup adds paper_sessions, paper_blocks, paper_progress, paper_commands, paper_events, indexes and immutable-row guards. No previous plans or recordings are migrated. For rollback, halt running sessions, wait for liquidation or preserve an explicit unresolved checkpoint, stop the API and retain a post-upgrade copy. Restore the pre-upgrade backup alongside the older build in a separate directory. Later paper records remain only in the retained copy.
