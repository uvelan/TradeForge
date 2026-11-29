# London CISD v1

Select a frozen EURUSD M1 BID session with GBPUSD M1 BID on the same feed. In the Market Terminal inspector open **London CISD v1**. The report reads only closed observations available at the replay cutoff. The optional swing sweep uses the configured pivot period. London dates use Europe/London; the inspector also displays IST. M15 context uses only complete, contiguous, shared UTC buckets of 15 one-minute children. The matching width is zero. A selected M15 confirmation is carried forward from the M1 trigger. No additional M1 SMT or PSP is required.

The reference is the first open of the preceding consecutive opposite-colour M1 candles. The directional trigger must close strictly through that price. Dojis break the run. Both the trigger confirmation and the first wick retest must occur in [10:00, 10:15) London. The last reference candle, trigger and immediately following candle define the only eligible FVG. It must have positive width. The retest starts one candle later; exact contact counts. A close beyond the far edge invalidates first. A delayed earlier observation postpones a decision until the complete retest sequence can be verified. The receipt distinguishes retest candle open, nominal SMT time and modeled availability.

| Controlled case | Observed |
| --- | --- |
| Bullish, reference 1.10100 | Trigger 10:01, zone 1.10080–1.10110 available 10:02, boundary tag 10:03 |
| Bearish, reference 1.10100 | Trigger 10:01, zone 1.10090–1.10120 available 10:02, boundary tag 10:03 |
| Equality, wick-only close, doji, zero-width zone, close through far edge, split sweep/reclaim | No eligible plan |
| Shifted peer, missing peer/M1 witness, 10:14 candle confirming at 10:15 | No eligible plan; failures, missing evidence and expiry are distinguishable |
| Browser and API restart | One pass, one capture, zero paper events. Returned to primary 10:02 at cutoff 10:03. [Receipt](controlled-restart.json) |

The eligible action selects the decision candle and its cutoff. Attach the chart and explicitly choose a plan or pass. A failed setup offers the reason to pass. The example reward-to-risk is 1:2 planned. No execution price, fill, TP or account P&L is inferred.

On the **genuine 13 November 2026 Dukascopy** M1 BID exports the 10:15 London report recorded ten failed candidates and zero eligible plans, with default width 3, tolerance 0.5 bp and one shared confirmation bar. Both catalog IDs and SHA-256 digests are verified before reading the Parquet bytes. Availability is modeled at nominal close. [Recorded window](recorded-2026-11-13.json)

```powershell
.venv/Scripts/python -m pytest -q research_backend/tests/test_london_setup.py research_backend/tests/test_smt_authority.py
.venv/Scripts/python -m scripts.verify_london_archive
node frontend/capacity-e2e/verify-native-replay-browser.mjs --london-setup --workspace storage/london-v1 --output storage/london-v1-result.json --api-port 8846 --ui-port 4846
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

The synthetic fixtures exercise winter, summer and both London offset-change dates. The browser test uses real Parquet and SQLite in a disposable workspace. Its first run needed a committed checkpoint to enter via Resume saved replay; a subsequent test correction reacquired the timeline locator in the restarted browser. Independent review exposed a backdated retest after a delayed miss, a delayed M15 witness, and a failed trigger that could open the latest candle. Dedicated regressions pin those cases. Revert the feature commit and restart the local application to roll back. Existing receipts need no migration.

## Independent review on the merged scan and journal base

Main `2a7ce6d2540d91d530afc82c559c7efe00914b07` includes #53, #49 and #56. The review reproduced two missed setups on `b672e90f2aa5e18d48145c00c951924f57324692`. A 09:58 trigger first delivered at 10:00 was omitted by a scan starting at the 09:59 open. The corrected scan evaluates the delivery boundary and retains the original candle open. A 10:15 confirmation remains outside the window. A late M15 child that becomes available only after the trigger still cannot qualify it.

In the optional-sweep control, changing the 09:57 candle's delivery from 09:58:00 to 09:58:01 hid an earlier confirmed swing in both directions. The 09:57 candle can never confirm a swing strictly before the 09:58 reference run. The correction starts the swing search at the last open that could contribute before that boundary.

For the controlled winter cases, both lanes had pivots on the 08:00 and 09:00 UTC M15 opens. They first became knowable at 08:45 and 09:45 respectively. The 09:45 shared confirmation candle closed at 10:00. The M1 reference run started at 09:58, the trigger closed at 10:01, the FVG became available at 10:02, and the 10:02 retest became eligible at 10:03. Rewinding the terminal before confirmation removed the eligible action. Advancing and reopening after restart reproduced the [controlled bookmark and both pins](controlled-restart.json). The genuine default report matched the [committed receipt](recorded-2026-11-13.json) across all fields.
