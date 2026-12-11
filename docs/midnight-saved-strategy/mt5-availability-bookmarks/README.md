# Saved availability and inspected-candle bookmarks

Reviewed [0d9b8e3](https://github.com/uvelan/TradeForge/commit/0d9b8e37dbd48c5fcd83874ee343bad675e8cfb8). Product changes are in 58e7d0c, with fixture isolation and source-detail checks through 7fde7f1.

| Finding | Verified correction |
| --- | --- |
| Blind review replaced a supplied arrival with nominal close | The controlled final M1 bar closes at 10:30 UTC and becomes available at 10:31 UTC. Snapshot readback reports 10:31. The 10:30 and 10:30:59 plans expose and assess nine candles. Equality exposes ten with the final receipt at 10:31. Winter, summer, missing-receipt fallback and undocumented-clock controls pass. |
| Bookmark surfaces used different candle clocks | Inspector UTC, slider text, confirmation, persisted bookmark and IST list resolve the selected pane and native candle. Two candles at position 10 reopen with their own OHLC and native identity at 10:20 / 10:21 UTC, or 15:50 / 15:51 IST. Companion selection and a UTC archive control pass. |

## Reproductions

[Availability before](availability-before.json) contains the original public responses and accepted assessments with ten bars at all three decision cutoffs. The [corrected API and restart receipt](availability-after.json) records nine, nine and ten, exact persisted prompt contents and immutable assessment rows after API lifespan restart. The first nine explicit receipts and delayed final receipt are controlled injections into the original recorded ten-bar fixture. The missing receipt case retains the modeled-close basis.

[Blind chart browser evidence](availability-browser.json) records the public prompts, actual plotted timestamp assertions and accepted assessments at all three boundaries. [Bookmark before](bookmarks-before.json) records the original 12:20Z inspector, boundary-candle UTC cache and incorrect IST list. The [corrected bookmark journeys](bookmarks-after.json) include selected UTC and OHLC, confirmation text, native checkpoint selection, old cached input, migrated state, reopened list text and companion state.

The corrected bookmark test includes a later companion bar in the sparse terminal range. Its session differs from the primary-only red case because the frozen request has an additional pane. [Protected replay controls](replay-controls.json) retain the original primary-only session identity and cover ordinary, sparse, summer and companion replay. Native chart coordinates, selection times and replay positions remain separate from UTC display.

Old broker UTC caches are resolved again against the original saved session and pane. Missing and incorrect caches are repaired without changing their native identity. A deliberately unavailable saved session remains explicitly unverified. The UTC-native archive continues using its original UTC axis.

## Verification

- 91 backend tests passed, including the previous 87 controls and four new availability cases. Damaged-partition zero-write checks, sparse eleven-position replay, later companion arrival, first-ten and partial-tail selections from 2,010 rows remain green.
- The 21 protected recorded-clock Chromium tests, three delayed-availability journeys and two bookmark journeys passed. Bookmark and availability fixtures have separate disposable servers so they cannot alter the protected replay datasets.
- TypeScript, production build and all 53 frontend unit tests passed.
- Previously assessed prompts retain their original immutable payloads. Fresh reviews after restart use the corrected availability. Source partitions and snapshot records are read, not rewritten.

Run the receipt verifier with Python from any directory. To regenerate the API/restart receipt from the checkout being tested, use:
`python scripts/probe_archive_availability.py docs/midnight-saved-strategy/mt5-availability-bookmarks/availability-after.json`.

Browser commands from frontend are `npx playwright test --config playwright.recorded-clock.config.ts`, `npx playwright test --config playwright.availability.config.ts` and `npx playwright test --config playwright.bookmarks.config.ts`. All three are included in the normal hosted workflow. The PR body links final push and PR workflow results.

These are recorded and controlled fixtures in disposable storage. No connected terminal or broker order was involved. The PR remains open for independent owner review.
