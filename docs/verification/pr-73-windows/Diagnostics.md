# TradeForge PR #73 · Targeted Windows diagnostics

14 December 2026 · [Draft PR](https://github.com/uvelan/TradeForge/pull/73) · Expected, detached and remote before/after **defc43c46bd5df779ec1aa0cacdf6cb3c9f052c9**.

**Seven coverage checks passed. The six HTTP 503 responses are explained. Attribution of the Midnight directory deletion remains BLOCKED.** These targeted findings leave the earlier 13/14 consolidated record and its exit code 2 unchanged. No release verdict or merge approval follows from this work.

## Evidence and recommended next steps

[Diagnostic records](diagnostic-records.zip) include the sanitized logs, original and replayed HTTP requests, chart comparisons, account events and session summaries. See the [chart rewind comparison](axis-6.png), [coach after restart](confidence-reopen.png), [earlier verification](Verification.md) and [original verification records](records.zip).

Before another consolidated run, move verified source staging outside temporary cleanup roots and prevent the offline UI from requesting disabled MT5 services. Keep provider guards and preserve the first-attempt evidence.

## 1. Midnight staging · BLOCKED on deleting process

**Confirmed cause of the blocked job.** The original preflight copied and hash-checked 639 files. The PR #73 runner then saw the configured source directory missing at job dispatch, before starting the Midnight browser process. scripts/verify_changes.py lines 197–200 tests that path lazily. This is independent of browser timeouts and strategy outcomes.

**Forensic evidence.** The original PR #73 reference parent was created 14:36:58 IST. Its last write was 14:40:26, after the run started at 14:37:15 and before the 15:04:20 job gate. The PR #71 and #72 reference parents changed at 14:40:25 and 14:40:26 respectively. All three lost their Midnight subtree. Four earlier reference parents also share a change time on 13 December. A directory write timestamp is circumstantial evidence, not a file deletion audit.

**Reproduction.** The original staging routine used shutil.copytree, preserving December 6 write times on 639 of 639 files. The separate catalog/CSV procedure used copyfile. Fresh byte-only copies had zero files aged at least seven days. Both Midnight variants survived the verifier's environment setup and scratch-directory cleanup. Their hashes remained identical. A similarly dated later copy, approved73, also survived. Windows temporary-file cleanup exposes a LastAccess setting of 7, and automatic cleanup is enabled. That setting alone does not prove the applicable age test or the responsible process. No matching removal event was found in the checked logs. The last reported SilentCleanup run was later than the suspected incident. A system or external cleanup of old temporary content is plausible, not proven. No cleanup tool was triggered for this experiment.

**Correction.** Stage an identity-addressed read-only source snapshot outside OS temporary and runner scratch roots. Use a separate writable scratch root per job. Verify manifest, file count and SHA-256 before scheduling and immediately before use. Preserve provider timestamps in the inventory. Record directory changes with timestamps and scoped OS file auditing if authorized. Distinguish a missing original from a vanished verified copy. Never silently substitute fixtures. See staging-history.log, events.log, cleanup-info.log, staging.py.log, original-source-receipt.log, jobs/report.json in the earlier records.zip and source-final.log.

## 2. Offline launcher · PASS for diagnosis, console errors reproduced

I replayed the six previous HTTP requests individually against the production launcher with a new disposable profile. A separate Chromium navigation reproduced the same six failed request URLs including multiplicities. Both health routes were HTTP 200, research execution was false, MT5 was DISCONNECTED, and there were no page exceptions. The raw browser error count remains six.

|Original request under /research/api/market|HTTP|Body detail|
|---|---:|---|
|mt5/symbols, first discovery|503|MT5 Python package is unavailable|
|candles, EURUSD M5, 200, include_latest=true|503|MT5 Python package is unavailable on this system|
|candles, GBPUSD M5, 600, include_latest=false|503|Same unavailable package|
|candles, EURUSD M5, 600, include_latest=true|503|Same unavailable package|
|mt5/symbols, second discovery|503|MT5 Python package is unavailable|
|mt5/stream, GBPUSD M5, 10, include_latest=false|503|MT5 Python package is unavailable on this system|

**Confirmed chain.** scripts/terminal.py serve explicitly blocks MetaTrader5 imports before loading the application. The terminal still requests MT5 discovery, history and streaming. research_backend/app/market.py reports the guarded adapter as unavailable. research_backend/app/main.py maps these failures to HTTP 503. Chromium logs the HTTP failures. The prior supplemental smoke assertion required zero errors of any kind, which conflated this expected provider refusal with an application exception. See 503.json, launcher.log, original-browser.json, terminal.log and launcher.cjs.

**Correction.** Expose the offline provider capability on bootstrap and suppress unsupported discovery, candle and stream requests when disabled. Show a disconnected status with a saved-source choice. Keep the server guard. Until then classify only the specific guarded endpoint, status and unavailable-provider response combination. Continue failing other errors. No assertion or application change was made.

## Seven targeted checks

|#|Result|Executed evidence|
|---|---|---|
|1. Inclusive date boundary|PASS|May 1–31 2026 returned 200 with 21 scheduled dates and 42 unique sessions. Extending through June 1 returned 422 without another saved run. A second sparse boundary also passed. See month.py.log, month.json and batch.py.log.|
|2. Symbol isolation|PASS|June 8 AUDUSD had 25,566 quotes, one case, zero decisions. GBPUSD had 25,313 quotes, two cases and one decision. Distinct IDs, per-symbol requests matched their mixed rows, reversed input order reproduced the same result. The May batch had exactly one run per scheduled date and symbol. See batches.json.|
|3. Strategy and manifest pins|PASS|Revision 2 used a different variant and distinct run identities. Version 1 reproduced exactly after the edit. Both pinned the expected historical manifest. A disposable manifest changed by one whitespace byte returned 409 without adding rows even for cached runs. Restoring the original pin reproduced the earlier response. See version.py.log.|
|4. Plan matching|PASS|Starting with a matching outcome, I added one mismatch at a time for symbol, direction, timeframe, session and strategy. Only the matching trade ID survived each step. A later case-only strategy-label variation matched by design. Matching is by trimmed case-folded strategy label, not a cryptographic strategy ID. See matching.py.log.|
|5. Coach persistence|PASS|Chromium saved LOW, MEDIUM and HIGH for R-00001 through R-00003. All three confidence labels and full API receipts matched after page reload and a second launcher process using the same profile. Both screenshots have identical hashes. See confidence.json, confidence-save.png, confidence-reopen.png and coach.cjs.log.|
|6. Sparse chart rewind|PASS|A temporary Vite harness loaded the existing PriceChart and actual chart library. Fifteen bid/ask transitions across 42 slots included four empty intervals, consecutive gaps, trailing whitespace, SMA5 and SMA10 warm-up, rewind to one slot and re-expansion. Every priced series matched independently prepared inputs. Time coordinates including missing slots matched a fresh chart, remained uniformly spaced and all 15 rendered chart images matched their fresh counterpart. This exercises the renderer with controlled inputs, not an independent test of upstream averaging. See axis.cjs.log, time-axis.json and chart-6.png.|
|7. Manual and trailing protection|PASS|Four historical BUY/SELL cases raced identical manual requests. One protection event per request, stale conflict 409, no immediate level change, break-even and trailing stops tightened monotonically. Each replay reconciled two fills. In the forward case a queued quote 400 ms before submission improved the stop to 110070. The target stayed 110210 until a later quote selected 110180. The weaker pending stop 109960 could not loosen 110070. Final exit at 110065, net +2,750 cents, audited cash 1,002,750 cents. See queued-events.json, queued.py.log, protect.py.log and the four side-specific event logs. Finite interleavings cannot prove every possible race.|

## Method and limitations

Only external diagnostics were used. commands.log lists the external probes. The temporary scripts remain local. Use the checked-out worktree as working directory, the locked Python environment, offline import guard and a new disposable profile per probe. The batch and version diagnostics intentionally share saved state. The coach used two controlled background/start-stop cycles. Chart diagnostics used Chromium with an ephemeral loopback Vite server. No production code or repository tests were changed.

Initial diagnostic errors are preserved. The first revision submission incorrectly carried the strict variant's effective configuration into a baseline revision. The server correctly rejected this inconsistent definition with 422. version.py omitted the incompatible derived configuration and validated the new revision. Two early external chart harnesses timed out loading their diagnostic entry, first with a 404 and then a Vite connection error. Neither reached the chart comparison. chart3.cjs corrected external loading and axis.cjs added explicit spacing assertions. The initial Vite log has its ephemeral socket token redacted in the bundle.

Original 649-file inventory matches the earlier baseline. The 639 original quote hashes and the current staged copy matched after diagnostics. Detached worktree clean, both launcher ports released, no matching residual diagnostic processes or managed receipts. During the diagnostic run there was no full suite, broker connection, commit, push, merge or hosted check. See final.log and inventory.log. The original operator data and raw market files are excluded.
