# Check saved history and request missing sessions

Open **Data and practice** in the connected markets desk. Choose the venue, first day and last day. Open **Resumable downloads** (or **Resumable downloads and issuer watchlists** for India). Select **Check coverage**. This preview uses the local database without logging in, downloading anything or submitting orders.

## Choose a scope

- For India, use one exchange and 1–12 distinct symbol and ISIN pairs. Supply the exact exchange symbol and corresponding ISIN, one pair per line for a watchlist. A dated listing register is optional. Use completed IST dates from 2022 onward.
- For FX, choose one instrument and an inclusive range of UTC hours within each selected day. Use completed UTC dates from 2000 onward. The Dukascopy importer accepts EURUSD, GBPUSD, USDJPY and XAUUSD. Other connected FX symbols can be reviewed for daily evidence.
- Both selections allow at most 90 calendar days. Select a shorter period if an instrument has over 500 intraday trade revisions in that period. The preview supports up to 50 current saved daily series per instrument.

## Interpret the rows

Open **How are gaps counted?** for the simulated example in lesson `archive.coverage.v1`. In a cash session with 375 scheduled minutes and 370 matching opens, 375 − 370 leaves five missing minutes. One eligible session requires one date in a new request. A recorded holiday next to it contributes zero. For a three-hour FX window, claims for the first and last open hour leave only the middle hour eligible if no other import overlaps. Practice by opening a result and toggling **Only eligible gaps**. Both the example and the filter stay local.

| Status | What the evidence means |
|---|---|
| Complete | One undisputed, matching Upstox session covers the current scheduled minute opens, including any early close or trading breaks. |
| Partial | A single valid revision lacks scheduled minutes. The count includes a missing tail after an early import cutoff. Multiple revisions cannot be added together to fill gaps. |
| Missing | No matching Upstox session or Dukascopy hourly import claim is available. A gap can remain after a provider returns no data. |
| Claimed | A Dukascopy import has that exact hourly interval. This measures registration only. Quote completeness, arrival order and fill eligibility require independent verification. |
| Overlap | A wider or overlapping FX import needs separate review. No overlapping hour will be requested. |
| Reference | Other cash trade revisions and observed daily bars are shown separately. Daily entries identify the latest available saved revision per date, provider and basis. A date without a daily observation supplies no daily evidence. These sources cannot satisfy Upstox gaps. |
| Closed or unknown calendar | The schedule indicates a closure or lacks the required evidence. Verify special sessions and exchange holidays. The FX check uses the app's weekly New York calendar and does not certify provider holiday availability. |
| Disputed or identity mismatch | Review the frozen revision, schedule, ISIN and listing dates. Resolve conflicts before requesting affected history. |
| Unsupported | The current hour importer has no route for this symbol. |

First and last observations use minute opens in IST, claimed tick times in UTC when present, or daily date labels. A missing timestamp or publication delay remains unknown. An import timestamp cannot establish when a provider first published prices. No provider rights are inferred from authentication, saved history or a successful request.

## Request gaps

Manual day overrides take precedence. The NSE cash calendar covers 2022–2026, including the [2025 Budget session](https://nsearchives.nseindia.com/content/circulars/CMTR65729.pdf), [2025 Muhurat hour](https://nsearchives.nseindia.com/content/circulars/CMTR70319.pdf), [January 2026 election closure](https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf) and [2026 Budget session](https://nsearchives.nseindia.com/content/circulars/CMTR72349.pdf). The [November 8, 2026 notice](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) specifies 14:20–15:30 IST, with continuous trading ending at 15:15 for closing-auction stocks.

On [March 2](https://nsearchives.nseindia.com/content/circulars/MSD60677.pdf) and [May 18, 2024](https://nsearchives.nseindia.com/content/circulars/MSD61893.pdf), the 10:00–11:30 break leaves 105 trading minutes. Matching Upstox schedules retain this break. BSE coverage is limited to separately verified dates. Settlement calendars require independent evidence.

If an exchange announces a trading day without giving times, daily history can still flag a potential missing daily bar. Minute coverage waits for verified hours. Previously saved daily reports retain their original gap lists.

Review **Only eligible gaps**. The permission checkbox covers every eligible row in the preview across all pages. Confirm only if you have permission to obtain this history. Select **Queue missing history**. For cash, an Upstox data token must be configured on the server. Current listings are checked by the importer. Dated listings stay pinned by exchange, ISIN and effective dates.

The API checks the evidence again before inserting work. A changed preview, closed window, unsupported symbol or blocked session cannot authorize new work. The job covers eligible rows only. Partial Indian sessions require a new request for the whole affected session because the provider takes date ranges. Adjacent gap days share a request for up to 27 days within the same listing interval. FX requests group adjacent missing hours on a single UTC day. This path does not start daily continuation, recover through a different provider or queue issuer downloads.

Each gap page stores its own evidence digest. Immediately before provider dispatch, including after a restart, retry or resume, the worker rechecks the selected dates, identity, calendar and saved observations for that page. Changed evidence stops the entire affected page with **Coverage changed. Preview gaps again.** Other pages remain independent. Check coverage again and confirm any remaining gaps to create an updated job. A request already sent cannot be recalled.

Use the existing **Check progress**, **cancel** and **resume** buttons with the returned job ID. Repeating the same page plan with identical evidence returns the existing job. Cancellation does not remove already saved history. Check coverage again after completion. A download receipt alone cannot establish that gaps were resolved.

## API and offline verification

Under `/research/api/markets`, send a trusted local JSON POST to `/archive/coverage` with a selection like this synthetic example.

```json
{"kind":"INDIA","start":"2025-02-03","end":"2025-02-04","assets":[{"venue":"NSE","symbol":"TEST","isin":"INE000A01001"}]}
```

For FX use `kind` equal to `FX`, omit `assets` and provide `fx` with the symbol, matching start and end and integer first_hour and last_hour from 0–23. The response includes a preview digest, rows, status counts and the number of queueable rows. The explicit POST to `/archive/coverage/queue` takes the same selection under `selection`, the digest under `preview` and boolean `confirm` set to true. It returns the standard archive progress response. HTTP 409 requires another preview or evidence review.

Run `python -m pytest -q research_backend/tests/test_archive_coverage.py` with the project dependencies. Tests create a disposable database and exercise dispatch using offline doubles.
