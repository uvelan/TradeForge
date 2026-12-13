# Recording signal monitor

The monitor runs on the local API and consumes TradeForge tick recordings. It has no broker connection of its own. Alerts are research observations. They never authorize an order, paper fill, plan, AI decision or strict SMT confirmation. Market coverage, delivery order across instruments and broker freshness remain unverified.

## Use it

1. Open **Market Terminal → Recordings → Signal monitor**. Choose **Configure rules** and **Add rule**. Give the rule a unique name. Enter the exact broker symbol, including any suffix, or keep `*` for every recorded symbol. Pick a condition, direction, price side and UTC timeframe.
2. Save up to 12 rules. Automatic monitoring starts disabled. Enable it before starting a new manual or scheduled tick recording. Each new session freezes the saved revision. Changing or disabling the settings affects future starts. Stop the recording to stop further input to its existing watch. Sampled quotes and recovery backfills never start automatic watches.
3. Start a tick recording from Data Library using your existing approved source. The live recording view shows the pinned revision, evaluated and incomplete counts and latest match. The local API must keep running. Closing the browser leaves the watch active. No external notifications are sent.
4. For historical research, select a finished tick session from Recent or Archive, including a recovered session, then use **Scan selected recording**. Scanning works with automatic monitoring off. A session and revision identify a single run. Repeating the request opens the existing run, preserving whether it was captured automatically or requested later. A different rule set starts a separate run. Scanning opens only that run, even when it has zero matches. Choose **Show all runs** to compare the selected session’s rule revisions.
5. The inbox refreshes every three seconds. Filter by exact symbol, review status, capture or historical scan, and optionally by the selected session. The latest eight runs show progress. The inbox shows 25 alerts at a time. A completed run with zero evaluations provides no tested signal opportunities. Check symbols, duration, gaps and warm-up. Retry an errored run from its last committed checkpoint.
6. Expand **Evidence & review** to inspect rule inputs, source feed, cutoff and timestamps. Add a note, mark reviewed, dismiss or reopen. Download the evidence JSON for the saved rule, evaluated values and complete review history. Save edits before navigating away. Drafts survive inbox refreshes, filtering and alert replay while the monitor stays open. If someone else saves a review, choose **Use saved note** or **Keep my draft** before saving. A stale save returns HTTP 409.
7. Choose **Replay at alert**. The snapshot starts at the first successful recording window that confirmed the candle. It can include ticks from the following candle received in that same batch. Rewind, step or switch interval and side. **Latest** stays at that batch. **Back to alerts** returns to the inbox with the filters retained.

## Rule definitions

The same evaluator handles background capture and historical scans. Each rule operates independently on the selected bid or ask series. A direction filter suppresses the other direction. Prices equal to a boundary never trigger a new signal on that bar.

| Condition | Up | Down |
| --- | --- | --- |
| Range breakout | Close above the maximum high of the previous 2 to 50 bars | Close below their minimum low |
| SMA 5 / 10 cross | Five-close average moves from at or below the ten-close average to strictly above | Reverse crossing |
| Three-bar fair value gap | Third low strictly exceeds first high | Third high strictly below first low |
| Price level cross | Previous close at or below the level, current close above | Previous close at or above the level, current close below |

The range rule can match successive closes. The three-bar gap rule records formation only. The moving-average test uses eleven closes and decimal sums. Timeframes are M1, M5, M15, M30 and H1. The recording limit is eight hours. A rule must fit into that time with room for confirmation. For example, an H1 SMA cross requires eleven hours and is rejected.

## Time, concurrency and recovery

- A bar closes at its UTC end. It becomes eligible once a successful tick read reaches that end plus the recorder's two-second overlap. Late ticks in the reconciliation interval count. A recording ending sooner leaves the tail ineligible. An empty read can confirm a bar while the tick count stays unchanged.
- A rule needs a full contiguous window of observed bars, with a tick in every constituent minute. A clipped or missing minute skips the affected window. Counters refer to rule and symbol evaluations following warm-up. The saved source clock, confirmation window and local detection times are distinct.
- The monitor reads a consistent snapshot and evaluates up to 30 minutes of new closes per checkpoint outside the write lock. Successful publication advances the checkpoint and writes alerts atomically. A conditional update prevents a competing worker from publishing the same checkpoint twice. Restart continues pending work. The normal API lease policy still governs an interrupted recorder.
- A replay pin binds recording ID, attempt, tick count and exclusive market-time cutoff. A different recording or a position beyond the pin is rejected. Snapshot views suppress later recovery links, counters and failures. The full recording remains available separately.
- Rules, signals and review history use immutable SQLite rows. The monitor adds no entries to the original JSONL recording or archive. Alert evidence remains in the research database. Back up the complete database and archive together with the API stopped. For rollback disable automatic monitoring, finish active recordings and preserve the additive tables.

## Local API

The watch endpoints live under `/research/api/market/engine/watch`.

| Route | Use |
| --- | --- |
| GET and POST `/settings` | Load and save the current rules with the expected revision |
| POST `/scan/{recording_id}` | Scan a finished tick session using the saved revision |
| POST `/runs/{id}/retry` | Requeue an errored run |
| GET `/inbox` | Filter by recording, run_id, symbol, origin or status, page with before |
| GET `/alerts/{id}` | Download the alert and reviews |
| POST `/alerts/{id}/review` | Append a review using the current review revision |
| GET `/research/api/market/engine/sessions/{id}/frame?alert_id=N` | Bounded replay with optional position, timeframe and side |

Use the [local verification runner](LOCAL_VERIFICATION.md) with the merged PR #66 baseline. The shared database and startup changes select the full suite. Run only against isolated storage with approved read-only fixtures. The recorder browser suite seeds a disposable four-minute sequence through its test-only application. It exercises a historical scan, review persistence, bounded replay and automatic detection. No MT5 session is needed.
