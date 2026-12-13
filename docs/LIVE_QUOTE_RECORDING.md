# Live market data and recording · MT5 quotes and tick history

See the [Market Data Engine](MARKET_DATA_ENGINE.md) for synchronized monitoring, playback, retention and the [combined Windows check](MARKET_DATA_WINDOWS.md).

## Operator workflow

Open **Data Library → Live quote recorder**. Enter one to eight distinct MT5 symbols separated by commas. Use the broker's exact spelling, including any suffix. Choose a polling interval of 1, 2, 5 or 10 seconds and a duration of 1–480 minutes. Select **Start recording**. The research API owns the session, so changing pages or closing the browser leaves it running. The selected instruments may be added to MT5 Market Watch.

**Sampled quotes** is the default. Inspect the latest bid, ask, market time, receipt time and quality for each symbol. Every sample represents one poll. Several polls may show the same quote and trades or price changes can occur between polls. Counts include unavailable observations. Missed polls count skipped sampling intervals. The two symbols in a batch are read sequentially and may have different receipt times.

Select **Stop recording**, then **Download JSONL**. Reopen completed runs using **Recording history (UTC)**. The first line contains the format, provider and recording summary. Subsequent lines contain ordered observations. The database retains the original rows. Downloads are local research material. They cannot authorize fills, change paper trading, seed backtests or attest strict strategy decisions. The separate recorded candle capture controls continue to manage closed candle evidence.

## Sampled quote quality and failure handling

| Field or state | Meaning |
|---|---|
| `sequence` | Per-recording order beginning at 1, including repeated quotes and unavailability |
| `received_utc_ms` | Local UTC observation time in milliseconds, recorded after reading the terminal |
| `broker_ms` | Original MT5 millisecond label or second label multiplied by 1,000 |
| `market_utc_ms` | Converted time when the broker clock is known and unambiguous |
| CURRENT | The existing MT5 freshness check passed at capture |
| STALE | The verified time was older than 30 seconds or over 5 seconds ahead at capture |
| CLOCK_UNKNOWN | Valid prices and raw timestamp from a server with no verified UTC mapping |
| UNAVAILABLE | No usable quote. Bid, ask and source times are null |

A local clock jump, a changed server feed, a source timeout, or three consecutive polls with every symbol unavailable stop a run. Recoverable per-symbol outages are preserved. Feed identity uses the existing hashed server convention. No account login, server name or raw terminal error is included in the export. MT5 access is read-only and shares the terminal lock with other market readers.

One recording can own a research database at a time. Each poll commits all symbols together. A stop targets one recording ID, and late writes cannot reopen stopped sessions. Normal API shutdown interrupts an active recording. After a crash, a session with no heartbeat for 45 seconds becomes interrupted. Start a new session to continue. Never infer continuous coverage through downtime. Each run is bounded. Storage across runs grows until the operator manages the research database.

### Ownership, shutdown and timeouts

The API persists lease expiry as `INTERRUPTED / LEASE_EXPIRED` under the same SQLite writer lock used for starts, stops and batch publication. A healthy status read uses a read snapshot. A reader observing expiry discards its snapshot and rechecks under the writer lock. If the writer stays busy for one second, retry HTTP 503. An active session returns HTTP 409 on download. The writer checks the prior heartbeat and cancellation after staging the batch. A lost lease rolls back all staged observations, window statistics and cursor changes. Once stopped, complete, interrupted or failed, the original recording stays final. Export streams up to 500 rows per page against the final count.

Run a single local API instance for a terminal. Each native recorder request uses a fresh Python helper under the shared terminal lock. A 12-second monotonic budget covers lock acquisition (up to three seconds), startup, initialization, symbol reads and response handling. A busy terminal counts as unavailable. The helper checks database ownership and the deadline between symbols. Replies must match the run, request and mode and fit within 24 MiB. The API terminates only its helper on timeout or cancellation, waits up to two seconds for exit and blocks further native access if cleanup is still pending. The child also watches for a closed parent pipe. Windows virtual environments launch the underlying interpreter directly. The helper does not run the application server or close the desktop terminal.

Process startup adds latency and may cost polls. The deadline assumes a responsive OS and local filesystem. A native library can allocate its source array before Python can check the row count. Other terminal clients outside this API do not share its lock. After a timeout, inspect the last committed cursor before choosing recovery.

## Tick history and recovery

Select **Tick history** before starting. The recorder uses the existing MetaQuotes-Demo broker clock mapping. Unsupported servers and ambiguous daylight saving intervals fail closed. Verify broker behavior separately before relying on the timestamps. This release does not establish feed completeness, exchange arrival order or real-time execution quality.

1. Select exact broker symbols and a poll interval. The first history request runs after that interval. Both modes share one database owner.
2. Watch the exclusive UTC cursor, skipped duplicates, empty symbol reads and recovered retries. The cursor marks the end of successful requests. Even a connected terminal can return incomplete history or an empty interval. An empty read advances the cursor and is flagged. A failed request leaves the cursor unchanged.
3. Stop manually or let the recording reach its target. A manual stop cancels polling and can leave an unread tail. Inspect the saved session in **Recording history (UTC)**.
4. For a pinned feed with an unread tail, select **Recover unread interval**. This creates one linked session starting at the saved cursor. A manual stop caps the original range at stop time. For a failed or interrupted run, the new request ends at the earlier of the original deadline and the time recovery starts. Any remaining future time requires a new recording. If a recovery stops early, continue from that child.
5. Download the original and child separately. The original JSONL stays byte-identical. Recovery only requests the unread suffix. It cannot repair a changed overlap or search old empty windows. A session that never completed a successful read has no pinned feed and cannot initiate recovery.

### Evidence and limits

- The recorder requests up to 30 seconds of new history per read and rechecks up to two seconds of prior history. It commits all symbols, the window audit and the new cursor in one transaction. Rows arriving later than this overlap can be missed. Any changed or missing stored occurrence inside the overlap stops the run with `HISTORY_CHANGED`.
- Within a recording, `symbol`, `market_utc_ms` and zero-based occurrence `ordinal` identify a tick. Equal prices and identical events at the same millisecond are retained. Each batch is sorted by market time with configured symbol order breaking ties. Sequence records append order. Late additions have `late=1` and can precede earlier rows in market time.
- `received_utc_ms` records when the API obtained that symbol's history. Recovery does not reconstruct original arrival times. `broker_ms` preserves the raw label. Each row includes bid, ask, last, volume, real volume and flags. Tick JSONL uses `tradeforge.ticks.v1` and the header's `samples` counts stored ticks. Inspect the separate windows endpoint for the full request audit.
- If a request exceeds 50,000 rows, the recorder halves the unread whole-second span while retaining the overlap and lower bound. It makes at most five reductions per window and continues from each accepted exclusive end toward the original target. Reductions do not count as outages. `SOURCE_CAPACITY` means even the first unread second with overlap and rounded boundaries exceeded capacity. `TICK_LIMIT` means the recording cannot store the next complete batch. Neither advances the cursor. A changed overlap remains a separate integrity failure.
- For new windows, compare `from_ms` (including overlap), `cursor_ms` (first unread), `requested_until_ms` and effective `until_ms`. The audit records `subdivisions`, `rejected_rows` counted before abandoning oversized reads, `returned_rows` on the final attempt, `added`, `duplicates`, `late_count` and `remaining_ms` to the session target. Failed attempts keep the previous cursor. Older windows have null extension fields. The JSONL schemas are unchanged.
- Five consecutive unavailable reads stop the session. A 12-second read timeout, changed feed, invalid history, clock error or capacity breach stops it immediately. Limits are 50,000 returned rows across all symbols per request including boundary rows, and 2,000,000 stored ticks per recording. A rejected batch contributes zero ticks.
- The recording tables are independent of replay, order execution and strategy evidence. Stop both recording and recovery before rolling back. Retain the database if you need to reopen tick evidence after upgrading again.

## Preview candles from saved ticks

In **Data Library → Live quote recorder**, select a finished **Ticks** entry from recording history. Choose **Preview candles**, the exact recorded symbol, **M1** or **M5**, and **Bid** or **Ask**. The chart uses market time in UTC. The table lists the newest interval first. Hover over a table price to see the unrounded value.

The preview uses the selected session's committed interval from `from_ms` up to, but excluding, `cursor_ms`. It leaves unread time out of the chart. Open a linked recovery separately to inspect its observations. Each candle includes ticks at its opening boundary and excludes ticks at the next boundary. Late observations are sorted by market millisecond, then by the recorded occurrence within that millisecond. Each occurrence contributes once to the tick count.

| Interval | Interpretation |
|---|---|
| Observed | The read interval spans the entire bucket and each constituent UTC minute contains at least one tick. Missing broker events remain possible. |
| Partial edge | The recording begins or ends inside this bucket. Amber candles use available prices only. |
| Partial | A full M5 interval contains ticks in fewer than five minutes. The table shows how many minutes contain observations. |
| Empty | No tick was recorded for the symbol. The chart leaves a gap and the table has no prices. |

The API computes prices on demand without contacting the terminal or creating datasets, replay evidence or trades. A window with zero committed duration returns zero slots. The preview includes late observations and recovered history, so it cannot establish what a strategy knew live.

## API

All routes are under `/research/api/market/recordings` on the combined local server.

| Method and suffix | Result |
|---|---|
| POST on collection | Start with `{"symbols":["EURUSD","GBPUSD"],"interval_seconds":1,"minutes":30}`. HTTP 201 means the session was created. Add `"mode":"TICKS"` for tick history. Check status for actual data |
| GET on collection | Twenty latest sessions. Continue using `?before=<next_cursor>` |
| GET `/{id}` | Summary and latest observations by symbol |
| POST `/{id}/stop` | Stop that session. Repeating the request preserves its terminal state |
| GET `/{id}/samples?after=0&limit=250` | Ordered samples after a sequence, maximum 1,000 per page |
| GET `/{id}/ticks?after=0&limit=250` | Ordered ticks after a sequence, maximum 1,000 per page |
| GET `/{id}/candles?symbol=EURUSD&timeframe=M1` | Finished tick session only. Returns UTC slots with bid and ask OHLC, tick counts and coverage flags. Use M1 or M5. Active or sampled sessions return HTTP 409. |
| GET `/{id}/windows?after=0&limit=250` | Read audit after an attempt number, maximum 1,000 per page |
| POST `/{id}/recover` | Create a linked recording for the eligible interval. HTTP 409 when already claimed, unpinned or no interval remains |
| GET `/{id}/download` | Stream the finished session as JSONL |

## Windows offline verification

Use a clean detached worktree at the exact PR head. Record the SHA and confirm it still matches the remote branch at completion. Use a new virtual environment with the repository lockfile and retain the offline MT5 import guard from the sampled quote verification. Run from the repository root. Use free test ports and dedicated temporary storage. Do not expose a terminal, change accounts, place orders, modify source, commit, push, merge or inspect hosted workflows.

The backend tests substitute controlled MT5 observations. The specialized browser app uses an isolated temporary database and a fixture feed. The default browser app disables the terminal bridge. No real broker connection is needed.

```powershell
$env:TRADEFORGE_STORAGE = Join-Path $env:TEMP ("tf-ticks-" + [guid]::NewGuid().ToString("N"))
$env:TRADEFORGE_DATA_DIR = Join-Path $env:TRADEFORGE_STORAGE "research"
$env:TRADEFORGE_E2E_PYTHON = (Get-Command python).Source
$guard = Join-Path $env:TRADEFORGE_STORAGE "offline-only"
New-Item -ItemType Directory -Path $guard -Force | Out-Null
'import sys; sys.modules["MetaTrader5"] = None' | Set-Content "$guard/sitecustomize.py" -Encoding ascii
$env:PYTHONPATH = "$guard;$PWD"
python -m pytest -q research_backend/tests/test_recording_leases.py research_backend/tests/test_recorder_worker.py research_backend/tests/test_dense_recording.py
python -m pytest -q research_backend/tests/test_recording_candles.py research_backend/tests/test_tick_recording.py research_backend/tests/test_quote_recording.py
python -m pytest -q -rs
Set-Location frontend
npm ci
npx playwright install chromium
npm test
npm run build
npx playwright test --config playwright.recording.config.ts --retries=0
npm run e2e -- --retries=0
```

Retain exit codes, logs, recorder screenshots and skip reasons. Check preview prices, M5 gaps, stale symbol responses and unchanged exports. Verify the second-interpreter recovery test, same-millisecond duplicates, changed history, empty windows, stale writes, rollback and stopped export stability. Run the two source-dependent T10 cases separately against the previously approved read-only input if available. Report missing inputs and the Windows FIFO skip separately. Confirm a clean worktree, no unexpected data changes and no remaining test servers. Report offline and demo results separately.

## Optional demo validation

Keep this step out of offline verification. For a separately authorized Windows smoke test use an isolated data directory and a read-only demo terminal during active market hours. Record two symbols for one minute. Check quotes against the terminal, stop from a second tab, restart the API and compare the downloaded rows with the stored sample pages. Repeat with automatic stop. For Tick history, compare the same UTC range and both symbols with an independent terminal history read. Include millisecond occurrences, raw labels and flags. Verify recovery starts at the original cursor and preserves the original export hash. Record discrepancies and empty intervals explicitly. Do not place orders or use the operator's production database.

## Rollback

Download finalized evidence and shut down the local API. Back up the closed database before switching versions. The previous release lacks the publication and timeout protections, so keep recording disabled on that version. Roll back by deploying the previous API and UI together after stopping the recorder. The additive tables can remain in the database. Preserve the database and its journal files together.
