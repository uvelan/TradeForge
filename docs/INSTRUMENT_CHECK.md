# Check an instrument and a hypothetical price

Open **Data and practice** in the India or connected FX desk. Select a watchlist symbol and expand **Instrument and feed check**. Choose an IST date for NSE/BSE or a UTC date for FX. Select **Load day**. The registry uses one date key across the venues. Around midnight the date labels for the same instant can differ.

Each saved version contains one to four declarations across the three venues. Saving never starts a recording, creates a ticket, changes an account or fetches a quote. Existing replay and recording selections keep their original evidence. The registry is a preflight check for future paper workflows. None of its responses grant order authority.

## Save a version

1. Enter the exact mapping and minimum price change from the instrument specification. The form accepts decimal prices. The API stores integer price units at the displayed scale. FX also needs the lot size, quantity step and explicit weekly schedule.
2. For cash use a whole share, ISIN and exchange. Supply a **Listing register ID** from **Resumable downloads and issuer watchlists**. Each dated listing applies from the start date up to but excluding the end date. Kite needs a matching numeric instrument token in the listing's `provider_id`. The Upstox identifier combines the venue and ISIN. Never paste keys, login tokens or account details into these fields.
3. List the supported order types and select a settlement rule. Unknown terms, unsupported settlement segments, missing permissions or unknown publication delay block a candidate. A positive delay is suitable only for reference. Choose paper use only with appropriate permission. Personal declarations do not prove entitlement.
4. Review other members before saving. A revised listing register applies to the entire set for that date. To add a fifth member, first choose the member it replaces. If someone else saved a newer version, reload and compare before submitting again.
5. Inspect **Version and session evidence** for identity, mapping, source and effective hours. Keep the registry ID for repeatable reference. To undo a change, review the earlier declaration and save a new version. Older receipts remain available and cannot satisfy a current-version check.

NSE and BSE listings have different identities even for a shared ISIN. The current `issuer_id` is an ISIN-based link for the same security across those listings. Multiple securities of one issuer require an independent company mapping before portfolio exposure can use this field. Cash T+0 stays blocked until separate segment evidence is supported. BSE requires its own verified hours. See [dated calendar coverage](ARCHIVE_COVERAGE.md#request-gaps) for NSE amendments. A reported session can be scheduled today while the current clock is outside its intervals.

## Lesson instrument.mapping.v1

**Synthetic Indian cash example.** Suppose the declared tick is ₹0.05, both prices are positive, the saved BSE listing matches, and all other gates pass. A bid of ₹101.50 and ask of ₹101.60 are 2,030 and 2,032 ticks. An ask of ₹101.61 is off tick. A matching NSE symbol cannot substitute for the BSE listing. Removing BSE hours blocks the check even with valid prices.

**Synthetic FX example.** A EURUSD quote of 1.08001 / 1.08003 at a scale of 100,000 has a two-unit spread. An MT5 symbol suffix is part of the mapping. A feed change requires a new version. The initial candidate set includes EURUSD, GBPUSD, AUDUSD and NZDUSD. A usable weekly schedule is a provider-specific declaration. It does not verify provider holidays.

**Try a near miss.** During a scheduled interval, save a supported declaration. Enter two made-up prices, set the connection to Connected and choose **Check example**. Inspect every reason shown. Switch to Gap and check again. A transport break blocks eligibility. For a stale example, wait at least eleven seconds after registration, then specify an age of 11,000 ms. The maximum age is 10,000 ms. An observation before registration fails the clock check instead. Leave both fields empty to see the missing quote case.

A simulated paper candidate describes a single hypothetical observation at its displayed time. Reload after a calendar change. The session, mapping, delay, transport and clock gates need independent checks on any later live observations.

## Local API and verification

The normal manual application exposes these routes under `/research/api/markets/instruments`. The first supervisor release restricts its API to selected observation reads.

| Request | Purpose |
|---|---|
| GET with `?day=YYYY-MM-DD` | Load the current version. HTTP 404 means no registry for this day. |
| POST `/register` | Submit the complete set. Include the previous `expected_id` for replacements and `confirm_listings` for a changed cash register. A stale revision returns HTTP 409. |
| GET `/{id}` | Read a pinned version with its original evidence. |
| POST `/eligibility` | Submit the registry ID, evaluation time and optional synthetic quotes. A previous version, changed calendar or stale mapping blocks a candidate. |

See the [API fixtures](../research_backend/tests/test_instrument_registry.py) for exact input examples and the [browser tests](../frontend/e2e/instrument-check.spec.ts) for the local workflow. The hosted PostgreSQL rehearsal checks ordering for same-millisecond revisions, retry behavior and export into a portable SQLite copy.
