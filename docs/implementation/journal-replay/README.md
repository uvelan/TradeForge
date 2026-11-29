# Journal filtering and verified replay return

Reviewed baseline `31946e5278e9cbe949e53187c6850dadd14031b6`. The API regression uses a controlled 501-entry journal with EURUSD at the oldest position. The browser uses the retained 13 November 2026 Dukascopy M5 BID pair. Its oldest plan is GBPUSD at 13:20 UTC, cutoff 14:05. The additional 499 same-time Questions and the overwritten bookmark are controlled inputs in disposable storage.

| Action | Reviewed head | Correction |
| --- | --- | --- |
| Find the oldest EURUSD plan, also filtering by session, setup, decision, category and text | 500 entries loaded, EURUSD absent | One of 501; chronological cursor traversal returns all IDs once |
| Filter the genuine oldest peer plan and reopen after API/browser restart | GBPUSD absent from 500-row selector | One of 501; verified comparison candle, session, position and both archive pins |
| Change that capture from 13:20 to 13:00 while retaining its ID | Detail 409; shortcut opened 13:00 without a capture GET | Detail and shortcut both 409. The journal retains the pair filter and shows the checksum failure |
| Tag a Question or a plan-linked entry with a free-form no-trade tag | Pass | Unknown. A capture/pass writer records its origin; an undisputed pinned plan revision is a Plan |
| Inspect an image-only capture | Image available | Image and journal detail remain readable without a replay shortcut |

The initial page holds 50 entries; the maximum request is 100. Distinct filter values are also paged in batches of 50. Counts, initial choices and results share a SQLite read snapshot. Sorting uses creation time then immutable ID. Expanding capture detail and requesting replay each check the metadata and PNG against the saved capture ID. Listing the journal performs no capture GET and selects no PNG column.

Both write paths for a chart pass now mark the origin in append-only context. The historical reader recognizes the original capture, matching canonical title, chart category, only the original pass tag and absence of a plan link or superseded entry. A byte-identical manual recreation of the old writer record cannot be distinguished historically. Other ambiguous entries keep an unknown decision. The journal detail and Markdown export omit internal classification metadata.

[Reviewed-head browser receipt](before.json) · [Corrected browser receipt](after.json)

## Windows reproduction

```powershell
.venv/Scripts/python -m pytest -q research_backend/tests/test_journal_pages.py research_backend/tests/test_workspace_tools.py research_backend/tests/test_workflows.py research_backend/tests/test_chart_snapshot_lanes.py
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run e2e -- journal-filters.spec.ts archive-replay.spec.ts learning-drill.spec.ts
node frontend/capacity-e2e/verify-native-replay-browser.mjs --forex-decisions --journal-integrity --csv storage/tf-i08e-source --bi5 storage/t06-input --workspace storage/pr56-review --output storage/pr56-review.json --api-port 8859 --ui-port 4859
```

Systematic debugging traced the first loss to limiting before filtering, and the integrity failure to navigating from list metadata. A disposable keyboard prototype retained the active pair and exposed retry on checksum failure. Independent ponytail review caught a Unicode search regression; a fresh API run verified case-insensitive matching of CAFÉ and all 56 setup choices across two batches.

Roll back the correction commit and restart the API and frontend. No database migration or receipt rewrite is required.

## Pass revisions and overlapping capture reads

On reviewed head `f2ef813546699acafd4f1e16889e54c35fb18faf`, revising the reason returned HTTP 201 and appended a journal entry. Searching for that reason under Pass returned zero matches. The corrected reader follows the saved predecessor chain to the original decision and checks its capture, pinned plan and signal links. The original and both revisions remain individually retrievable. A conflicting revision breaks the chain.

In the Windows browser journey the two deliberate reason edits grew the journal from 501 to 503 entries. Filtering and opening the captures left all counts unchanged. The latest correction reopened EURUSD at 13:20 UTC on 13 November 2026, with the original 14:10 cutoff and both archived pins. The appended notes and the checksum corruption are controlled. The paired chart candles come from the retained Dukascopy files. [Revision IDs, counts and archive pins](pass-revisions.json)

The reviewed shortcut and details each tracked their own request. When A completed first after B had been selected, B never opened. A keyboard prototype exercised a failed B followed by a successful A. It retained B's error in the journal. The Chromium regression exercises both response orders and both control assignments, including leaving the journal while verification is pending. Independent review checked the predecessor chain and cancellation when a control disappears.

Run the Windows commands above, adding `journal-replay-selection.spec.ts` to the Chromium command. The archive command exercises both corrections through **Revise entry**. To roll back, revert the pass-revision and replay-selection commit and restart the API and frontend. Existing append-only entries remain readable.
