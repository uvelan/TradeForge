# Market Terminal · Tick recordings

## Operator journey

1. Open **Data Library → Live quote recorder**. Keep sampled quotes for periodic snapshots or select **Tick history** and enter up to eight distinct broker symbols. Start recording and select **Monitor in terminal**. The **Market Terminal → Recordings** tab also opens sessions from Recent or Archive.
2. Choose M1, M5, M15, M30, H1 or H4 and either BID or ASK. Prices are aggregated from the same stored ticks. All panels share the same UTC interval and recording position. The browser polls a running recording once a second after the previous response finishes. The API keeps recording and monitoring when the browser closes.
3. Inspect the last market time, counts, pauses and empty intervals. Empty ranges are merged UTC minutes without ticks, including clipped minutes. Pauses are strictly longer than 60 seconds between observations or a read boundary and an observation. Both are observations about local data. Neither establishes the cause of a gap. Missing prices stay blank.
4. Stop recording. Use **Rewind**, **Next tick**, **Previous tick**, **Play**, the sequence slider or **Latest**. Step sizes of 1, 10, 100 and 1,000 advance the shared sequence after a 250 ms delay per completed frame. The last 12 visible events show source market time, local receipt time, recorded occurrence and late status. A replay step is an observation, not a wall-clock interval.
5. On disconnection the UI displays the failure and reconnects. The recorder keeps the existing five-attempt source retry policy, 12-second native timeout and 45-second lease. Check the cursor after interruption. At the latest position, use **Recover unread tail** for an eligible pinned session. It starts a separate same-feed recording. Use the parent and recovery links to inspect both. Changed source rows never overwrite the original.
6. **Archive session** writes the exact JSONL download to a separate file. **Collection → Archive** reopens the same recording and offers a checksum-verified download. The Data Library retains the full recording history.
7. Open **Signal monitor** to apply [versioned recording rules](RECORDING_SIGNAL_MONITOR.md), review matches and replay a frozen alert. Automatic monitoring is off by default.

## Time and evidence

- One SQLite snapshot supplies all symbols, the tick tape, cursor and monitor state. Tick sequence records insertion order within a session. The recorder orders each batch locally. This cannot establish exchange arrival order across symbols.
- Replay position zero contains no prices. Position N includes the first N recorded events. Candles use market millisecond and source occurrence for open and close. Later revisions to earlier minutes stay hidden on rewind. Empty reads up to the terminal cursor are visible at the latest position.
- M1 summaries advance atomically with new immutable ticks. Each batch updates affected minutes, including late occurrences. The engine rebuilds a partially visible minute from its original rows and aggregates higher frames on UTC boundaries. Pre-upgrade sessions remain readable by scanning the original ticks. They do not have historical background monitor events.
- The current bucket can change. An observed candle requires a full interval and a tick in each constituent minute. Amber marks a partial interval. Full broker coverage remains unverified. A missing minute resets the moving average and breakout history.
- SMA 5 and SMA 10 use consecutive closed observed prices for the selected side and timeframe. The five-bar monitor compares a sixth close strictly with the prior five highs and lows. Equality is inside. The current analysis is recomputed for the visible sequence. The background monitor logs M1 bid breakouts once the two-second overlap has passed and shows the latest 20 visible events. A recording ending before that delay can leave a close without a persisted event. Recovery monitors are retrospective. The selected-side analysis and the persisted bid monitor have distinct labels.
- This research view does not create market datasets, strict SMT evidence, trade plans, paper fills or orders. It does not run arbitrary saved strategies. Existing chart, candle capture and strategy review workflows remain separate.

## Scheduling and retention

**Schedule & retention** stores one revision-controlled UTC schedule per research database. Both automatic reads and age-based archival default to off. Enabling the schedule permits the local API to start tick reads in the selected UTC minute. Weekdays use UTC Monday–Friday. These are calendar days without broker holiday rules. The API must be running. Missed minutes are skipped. A conflicting recording records BUSY and remains untouched. Multiple attempts for the same UTC minute share a durable claim. Disabling future starts leaves active sessions running.

The archive age in days is independent of the schedule switch. Zero disables automatic archival. Otherwise one eligible ended session is considered each minute, oldest first. An archive is an additional copy. The policy preserves immutable source rows and does not reclaim database space. Keep disk headroom for the export and SQLite journal. Files are published without overwrite using a same-directory hard link. Use a local filesystem supporting hard links, such as NTFS. A missing or changed file fails verification. Archive replay reads the preserved SQLite evidence. A standalone JSONL file does not replace the database.

Run one local API per terminal. Shut down the API before a manual filesystem backup. Preserve the complete research database, journal files and adjacent `tick-archives` folder together. For rollback, disable scheduling and auto-archival, stop all recorders, back up, then restore the previous API and frontend together. Keep the additive tables. Do not remove pinned historical evidence.

## API

Routes are under `/research/api/market/engine` on the combined server.

| Method and path | Behavior |
|---|---|
| GET `/sessions?archived=false` | Thirty tick sessions, newest first. Pass the returned next cursor as `before`. |
| GET `/sessions/{id}/frame?timeframe=M5&side=bid` | Latest committed snapshot, including an active session. Use `position=N` for a finished replay. Active replay and sampled sessions return 409. Invalid sequences return 422. |
| POST `/sessions/{id}/archive` | Register an immutable SHA-256 receipt for the finished tick session. A retry verifies the prior file. |
| GET `/sessions/{id}/archive` | Check the file against its receipt before streaming. A mismatch returns 409. |
| GET `/schedule` | Settings, revision and last scheduled occurrence. |
| POST `/schedule` | Save the current revision, enabled, utc, weekdays_only, recording and archive_after_days. Omit last. Concurrent stale edits return 409. |

[Windows verification instructions](MARKET_DATA_WINDOWS.md) · [Recorder limits and time domains](LIVE_QUOTE_RECORDING.md)
