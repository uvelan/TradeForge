# Calendar source audit

The accepted population is Forex FactoryÃ¢â‚¬â„¢s full, unfiltered weekly calendar. Every USD, GBP, AUD or global event marked **High** in the visible snapshot is in scope, including speeches. The protocol was committed before the run. [Frozen criteria](../calendar-protocol.md)

| Source investigated | What the evidence establishes |
|---|---|
| Project archives, importers and frozen v1 receipt | The pinned MetaQuotes archive supplies bid/ask quotes. The project records the absence of a vintage economic schedule. [v1 report](../../README.md) Ã‚Â· [forex scan inventory](../../../implementation/FOREX-SCANS.md) |
| Original Fair Economy weekly JSON, XML, CSV and iCalendar | Queried Internet Archive CDX for all four original endpoints, including cache-busted URLs, from November 24, 2025 through November 30, 2026. The 388 returned records contain only the base URL or the vendorÃ¢â‚¬â„¢s version query parameter. Exact Memento time and the original CDX SHA-1 digest must match before recording a SHA-256. [Capture index](archive-index.json) Ã‚Â· [download receipts](acquisition.json) Ã‚Â· [parser ledger](snapshot-audit.json) |
| Alternative vendor CDN and next-week paths | The CDX searches for alternate hosts and next-week paths returned no usable full-week records. An archive miss supplies no coverage. |
| Federal Reserve, Bank of England, Reserve Bank of Australia | Dated announcements identify their own 2026 meeting dates. The Fed also published the statement time in Eastern time. The RBA specifies 14:30 Sydney time. The RBA website returned HTTP 403 to the raw downloader, though its announcement was publicly readable. The official pages cannot certify other high-impact releases. [Fetch receipts](official-schedules.json) Ã‚Â· [Fed](https://www.federalreserve.gov/newsevents/pressreleases/monetary20240809a.htm) Ã‚Â· [BoE](https://www.bankofengland.co.uk/news/2025/september/monetary-policy-committee-dates-for-2026) Ã‚Â· [RBA](https://www.rba.gov.au/media-releases/2025/mr-25-02.html) |
| Third-party GitHub mirrors | Forfac, created September 16, 2026, keeps a transformed CSV. Its scraper carries the last nonempty time forward and can return an empty impact label. The source pages for the vintage are unavailable for verification. Trade-backtest-tool, created September 11, 2026, merges by date, country and title and retains a single latest fetch timestamp. A rescheduled event may remain under its old key. Both lack the source-level replacement history required here. [Forfac parser](https://github.com/janickfarrell/forfac/blob/6324d6b0400eb5cc960bb449910ad76e589e73bd/forexfactory_scraper.py) Ã‚Â· [feed archive implementation](https://github.com/AnonimTM1/trade-backtest-tool/blob/b0878eb81667e685b616baed05ae6deb02d925b3/backend/app/data/news_feed.py) |

## Reading the receipts

The publisherÃ¢â‚¬â„¢s timezone-bearing JSON and TZID iCalendar agree with the XML and CSV rendered in UTC. For example, December 2 JSON, XML and CSV each contain 106 events. All three place Australian GDP at December 3 00:30 UTC and US unemployment claims at December 4 13:30 UTC. The December 3 iCalendar independently agrees on both. The complete exports also include unrelated countries, lower impact tiers, holidays and past events in the week. Those rows establish the scope. Forecast, actual and prior numeric values are excluded from normalization.

Each accepted event revision points to a source ID containing its original URL, archive URL, contemporaneous capture, retrieval time, reporting week, source timezone and digests. A publication is the first time that particular archived version is provably visible. A later acquisition only verifies its bytes. Captures after an opportunity cannot change that decision. The parsed week comes from the rows, including when a stale export is captured in the following week. The certified range is the overlap of plausible UTC and New York Sunday-to-Sunday weeks. Certificates are half-open. The gate checks every second of the closed Ã‚Â±30-minute interval and requires both currencies. Missing or ambiguous high times keep the affected currency/day unknown. A known high still blocks through both boundaries.

Each event identity derives from its reporting week, currency, normalized title and ordinal for repeated identical titles. A renamed event or a change in title order may appear as a withdrawal and addition. The status gate uses the complete contemporaneous set at each capture. A withdrawal proves a row disappeared from the vendorÃ¢â‚¬â„¢s schedule. Its cause may be a cancellation, reclassification, rename or source correction. Identical publication seconds use XML, CSV, JSON, then iCalendar priority. Once a weekly population is established, unchanged event and coverage facts retain their first evidencing source. The complete list of later corroborating captures is in the parser ledger.

An intervening CDX observation with unreadable or invalid bytes suspends clearance for still-active certified weeks until another complete schedule for that week is observed. This conservative rule was added before scoring. A previously observed timed high still blocks as the last verified schedule. A `cdx-gap` source records the hash of the canonical CDX metadata and labels the hash basis. When an indexed digest matches a byte-verified capture in the same format, the exact CDX record supplies the timestamp and the witness supplies identical bytes. Both locators are retained. For a CDX gap without such a witness, the unreadable payload's SHA-256 is unknown. Neither its scheduled week nor an event time is inferred.

## Reacquire and verify

Acquire into a local directory where you are permitted to retain original vendor payloads. The pull request contains derived scheduling facts and archive locators. This command uses only public endpoints. Preserve the published index and acquisition receipt so that reruns use the same capture list and the original recorded retrieval times.

```powershell
$cache = Join-Path $env:TEMP 'tf-midnight-calendar-raw'
$fetch = Join-Path $env:TEMP 'tf-midnight-calendar-fetch'
New-Item -ItemType Directory -Force $fetch | Out-Null
Copy-Item docs/midnight-fvg/v2/provenance/archive-index.json $fetch
python -m scripts.midnight_calendar_acquire $cache $fetch
python -m scripts.midnight_calendar_normalize $cache docs/midnight-fvg/v2/provenance/acquisition.json "$fetch/calendar.json" "$fetch/snapshot-audit.json"
Get-FileHash "$fetch/calendar.json",docs/midnight-fvg/v2/calendars/ff-weekly.json
```

The two SHA-256 values should match. If an archive response disappears or changes, use a permitted byte-identical local copy with the recorded SHA-256. A current calendar or an inferred publication timestamp cannot recover a lost historical version.
