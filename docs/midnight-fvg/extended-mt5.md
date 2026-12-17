# Extended Midnight MT5 comparison

The local Market Terminal replay offers extended MT5 inputs for Owner strict, Sequential, External and Context First. Choose the date range in Research inputs before selecting a date outside the original annual archive. A link binds the quote manifest, the normalized calendar, the rules, the workflow and the inclusive New York dates. Older saved results retain their original rule hashes.

## Timing correction in External v3.1

A sweep closing at 04:30 NY can still use the complete 04:30–04:45 M15 bar and a subsequent M3 close. A sweep closing at 04:33 cannot use the partly elapsed M15 candle. Its earliest confirmation would be 05:03, past session close. Reject these late starts before waiting for a price breach. At 04:45 expire setups still waiting for an M15 reaction. At 04:57 expire any that still require a later M3 close. No order can activate at 05:00. This is a scheduling correction, with no wider stop or exception for wicks.

The comparison includes the prior v3 logic as an audit control. It verifies identical executable decisions and execution events before and after the correction, then checks invalidations against raw MT5 bids. A short invalidates above its sweep high and a long below its sweep low. The event becomes visible at M3 close. The audit separately records the first crossing tick and whether the candle closed back inside. A setup cancellation is separate from an order cancellation or an exit.

## Reproduce

Use the project Python environment and a fresh directory for a new archive. The archive command includes seven days of warm-up. The end date is inclusive. For a new calendar, use a separate receipt directory and preserve the original raw cache. The normalized calendar must contain cutoff-visible coverage for both currencies. Any unverified period remains blocked.

```powershell
python -m scripts.midnight_archive storage/midnight-history --start 2024-01-01 --end 2026-12-16
python -m scripts.midnight_calendar_acquire storage/midnight-raw storage/midnight-receipts --start 20231224 --end 20261216
python -m scripts.midnight_calendar_normalize storage/midnight-raw storage/midnight-receipts/acquisition.json storage/midnight-history/calendar.json storage/midnight-receipts/audit.json
python -m scripts.midnight_compare --start 2024-01-01 --end 2026-12-16
```

For a repeat with the same pinned data, run only the last command with `--out` pointing to a new directory. The app discovers the default `storage/midnight-history/comparison/receipt.json`. Changed inputs invalidate the old comparison links. Store revisions separately. Data from the already inspected annual and December samples cannot serve as a new blind holdout.

## Separate historical sample

Keep the earlier archive in `storage/midnight-history/independent`. It has its own manifest, calendar and comparison receipt. The replay API verifies each receipt independently. The 2021–2023 dates precede the original test window. Report them separately from dates newly covered within 2024–2026. Both pairs use the same MT5 feed and share USD events. This is a historical time split, with no claim of statistical independence.

The December 16 expansion uses a saved CDX index, timestamped raw cache and acquisition ledger. Use the saved ledger to reproduce the exact normalized input. To refresh it offline from a complete saved index, pass `--cached-only` with the matching dates to `scripts.midnight_calendar_acquire` in a separate receipt directory. It verifies cached bytes against the indexed digest and checks the Memento timestamp. An identical same-format digest may corroborate another indexed capture. Each capture keeps its own publication time. Missing revisions still interrupt clearance, including when another format is present in the same second.

```powershell
$archive = 'storage/midnight-history/independent'
$study = 'storage/runtime/midnight-independent-20261216'
python -m scripts.midnight_calendar_normalize "$study/cache" "$study/acquisition.json" "$study/check-calendar.json" "$study/check-audit.json"
python -m scripts.midnight_compare --data $archive --start 2021-01-01 --end 2026-12-16 --out "$study/repeat"
```

Use an empty output directory. Compare the normalized calendar SHA-256 with the frozen input before rerunning. Fully covered means all 100 M3 bars in the midnight to 05:00 New York session and no unknown calendar interval from 02:00 to 05:00. A known blackout blocks trading and counts as a known decision. Partial sessions remain in the raw ledger, subject to the same checks at each cutoff.

## Archived weekly calendar pages

The additional archive at `storage/midnight-history/sources` uses the independent quote manifest and the same dates. Choose **exports + weekly pages** in Research inputs. Switching workflows keeps the calendar hash as well as the date range. The independent export-only archive remains available for comparison.

Source selection follows the [calendar protocol](v2/calendar-protocol.md). The public [Forex Factory calendar](https://www.forexfactory.com/calendar) supplies a second presentation of the same event population. The user-facing page and the original weekly exports can reflect different revisions. The published time for either is its exact archive capture. Keep each schedule in capture order. An unverified export revision still interrupts coverage. The absence of a dated page is never positive evidence of coverage.

For weekly pages the importer checks the HTTPS host, path, weekly query, capture identity, payload digest, filter selection, time zone, printed dates and event fields. Older pages identify shared times by the row grouping within a day. Structured pages must agree with rendered IDs or the rendered day, currency, event title and impact. Unsupported layouts and time zones remain uncertified. A general page index may include unrelated weeks or web challenges. Only direct payload captures enter the page parser. Weekly exports retain their entire CDX index, including unavailable revisions.

### Repeat from frozen evidence

Use a new output directory. The local raw cache, acquisition ledger and normalization audit are retained separately from the code. The first command replays the frozen ledger. Check the resulting digest against `input-pins.json` before comparing.

```powershell
$study = 'storage/runtime/midnight-sources-20261216'
$archive = 'storage/midnight-history/sources'
python -m scripts.midnight_calendar_normalize "$study/cache" "$study/acquisition.json" "$study/check-calendar.json" "$study/check-audit.json"
Get-FileHash "$study/check-calendar.json" -Algorithm SHA256
python -m scripts.midnight_compare --data $archive --start 2021-01-01 --end 2026-12-16 --out "$study/repeat"
```

### Build a new ledger from the local cache

The supplement tool reads saved CDX rows in timestamp, original URL and digest order. Export inputs are the primary and old CDN host indexes. Page inputs are unfiltered calendar and weekly URL indexes. Each cached response requires a timestamped receipt from `scripts.midnight_calendar_acquire.fetch`. Rebuilding a ledger can change retrieval metadata. Keep the original receipt and use a new name.

```powershell
$original = 'storage/runtime/midnight-independent-20261216'
python -m scripts.midnight_calendar_supplement "$study/cache" "$original/acquisition.json" "$study/new-ledger.json" --exports "$study/feeds.json" "$study/cdn.json" --pages "$study/ff.json" "$study/weekly.json"
```

## Independent broker replay

The 2021–2026 broker comparison uses two separate historical quote manifests with the same calendar SHA-256 and the same four rule hashes. The existing MetaQuotes-Demo model configuration stays frozen. Exness Standard is available only for historical comparison. Choosing Exness never changes a live feed or connects an account.

The [Exness tick archive](https://www.exness.com/blog/product/exness-tick-history-bid-ask-prices/) provides monthly UTC bid and ask quotes. The comparison uses the standard unsuffixed symbols, excluding other account variants. Exness can publish the current month through an earlier cutoff than the terminal. Preserve every update, including repeated millisecond timestamps, and never backfill missing intervals with another broker's prices. A day with no records remains unavailable. The eight preceding calendar days in the import include warm-up partitions and are excluded from reported sessions.

### Reproduce the comparison locally

The local study directory contains the downloaded ZIPs with adjacent receipts, the calendar cache, ledger and input hashes. Each monthly source URL has the form `https://ticks.ex2archive.com/ticks/{symbol}/{yyyy}/{mm}/Exness_{symbol}_{yyyy}_{mm}.zip`. A receipt named `<zip name>.json` binds the HTTPS URL (`url`), acquisition timestamp (`ts`) and raw file SHA-256 (`digest`). The Exness importer requires UTC timestamps, positive uncrossed prices at 0.00001 precision, chronological updates, the expected currency pair and the right monthly bounds. The comparison runner checks the monthly source identity of each Exness day.

```powershell
$study = 'storage/runtime/midnight-brokers-20261216'
$archive = 'storage/midnight-history'
python -m scripts.midnight_compare --data "$archive/brokers-mt5" --out "$study/mt-repeat" --start 2021-01-01 --end 2026-12-16
python -m scripts.midnight_compare --data "$archive/exness" --out "$study/ex-repeat" --start 2021-01-01 --end 2026-12-16
```

Use fresh output folders. To rebuild the independent day files from the retained monthly ZIPs, use a fresh archive and regenerate the calendar from the frozen ledger.

```powershell
python -m scripts.midnight_exness "$study/ticks" "$study/check-exness" --start 2021-01-01 --end 2026-12-16
python -m scripts.midnight_calendar_normalize "$study/cache" "$study/acquisition.json" "$study/check-exness/calendar.json" "$study/check-audit.json"
```

In replay, select the broker and matching calendar digest in **Research inputs**. Switching workflows retains both input hashes. The paired comparison counts a symbol and date only when both feeds have all 100 M3 candles and the news decision is known throughout the entry window. The stricter diagnostic also requires both previous FX days. Neither reporting filter changes the simulator. The original, independently expanded, and weekly-page archives remain available.

## Audit previous-day coverage

Use the two comparison receipts and their matching archives. The audit independently rebuilds minute coverage from the raw timestamps, checks each run's previous-day flag and reports the joint count only for pair-sessions with complete quote windows and no unknown news interval on either feed.

```powershell
$history = 'storage/midnight-history'
python -m scripts.midnight_context_audit "$history/brokers-mt5" "$history/exness" "$history/brokers-mt5/comparison-v4" "$history/exness/comparison-v4" "storage/runtime/previous-day-audit.csv"
```

The returned count keys are the previous-day availability flags for the first and second archive respectively. The CSV includes both feeds even when the current session is incomplete. Filter `matched` to reproduce the joint counts. Each interval is a New York start minute followed by a slash and its duration in minutes. The first five minutes after 17:00 are recorded separately and never counted as required gaps. The audit verifies prior-day availability without adding synthetic prices or changing any model rules.
