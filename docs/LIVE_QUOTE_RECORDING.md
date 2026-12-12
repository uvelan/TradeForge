# Live market data and recording · sampled MT5 quotes

## Operator workflow

Open **Data Library → Live quote recorder**. Enter one to eight distinct MT5 symbols separated by commas. Use the broker's exact spelling, including any suffix. Choose a polling interval of 1, 2, 5 or 10 seconds and a duration of 1–480 minutes. Select **Start recording**. The research API owns the session, so changing pages or closing the browser leaves it running. The selected instruments may be added to MT5 Market Watch.

Inspect the latest bid, ask, market time, receipt time and quality for each symbol. Every sample represents one poll. Several polls may show the same quote and trades or price changes can occur between polls. Counts include unavailable observations. Missed polls count skipped sampling intervals. The two symbols in a batch are read sequentially and may have different receipt times.

Select **Stop recording**, then **Download JSONL**. Reopen completed runs using **Recording history (UTC)**. The first line contains the format, provider and recording summary. Subsequent lines contain ordered observations. The database retains the original rows. Downloads are local research material. They cannot authorize fills, change paper trading, seed backtests or attest strict strategy decisions. The separate recorded candle capture controls continue to manage closed candle evidence.

## Time, quality and failure handling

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

## API

All routes are under `/research/api/market/recordings` on the combined local server.

| Method and suffix | Result |
|---|---|
| POST on collection | Start with `{"symbols":["EURUSD","GBPUSD"],"interval_seconds":1,"minutes":30}`. HTTP 201 means the session was created. Check status for actual quotes |
| GET on collection | Twenty latest sessions. Continue using `?before=<next_cursor>` |
| GET `/{id}` | Summary and latest poll |
| POST `/{id}/stop` | Stop that session. Repeating the request preserves its terminal state |
| GET `/{id}/samples?after=0&limit=250` | Ordered samples after a sequence, maximum 1,000 per page |
| GET `/{id}/download` | Stream the finished session as JSONL |

## Local verification

Use an isolated checkout with repository dependencies installed. The backend tests substitute controlled MT5 observations. The specialized browser app uses an isolated temporary database and a fixture feed. The default browser app disables the terminal bridge. No real broker connection is needed.

```powershell
$env:TRADEFORGE_E2E_PYTHON = (Get-Command python).Source
python -m pytest -q research_backend/tests/test_quote_recording.py
python -m pytest -q -rs
Set-Location frontend
npm ci
npm test
npm run build
npx playwright test --config playwright.recording.config.ts --retries=0
npm run e2e -- --retries=0
```

For a separately authorized Windows smoke test use an isolated data directory and a read-only demo terminal during active market hours. Record two symbols for one minute. Check quotes against the terminal, stop from a second tab, restart the API and compare the downloaded rows with the stored sample pages. Repeat with automatic stop and a temporary feed outage. Do not place orders or use the operator's production database.

Rollback by deploying the previous API and UI together after stopping the recorder. The additive tables can remain in the database. Preserve the database and its journal files together.
