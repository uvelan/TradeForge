# Terminal range positions and complete blind selections

Reviewed [e61cd85](https://github.com/uvelan/TradeForge/commit/e61cd85a552d6fac8f97a35cc15b4bfb0f11b1b1). The correction is in aa53333 with follow-up coverage and explicit unavailable-clock labeling through aa8ba2b.

| Regression | Corrected result |
| --- | --- |
| End of saved MT5 range indexed an absent primary candle | A range can have ten candles and eleven positions. The final position renders at 10:31 UTC while retaining the native 12:29 candle. Stepping back, returning, checkpointing and reopening preserve position 10 and its supported boundary. Frozen snapshot, submitted plan and downloaded manifest all use 10:31 UTC. |
| Blind reader loaded only the last 2,000 partition rows | Pinned selections are fully reconstructed, reconciled against their timestamp set and OHLC digest, and then filtered for decision-time eligibility. First-ten and partially overlapping selections from a 2,010-row partition now return all ten candles. Missing or damaged evidence blocks a new assessment, including retries with the observed hash. |

## Receipts

- [Terminal failure on the reviewed head](terminal-before.json) records the original undefined-candle error and exact range. The red Chromium regression used an earlier stored position before pressing End. The corrected checkpoint regression explicitly starts at position 9, verifies 10 / 11 at 10:30 UTC, and reopens position 10 at 10:31 UTC.
- [Terminal Chromium after correction](terminal-after.json) includes posted plan fields, persisted snapshots, downloaded manifests, checkpoint and page-error checks. Winter and summer terminal positions and the later-companion case succeed. The undocumented clock remains navigable with frozen actions disabled. The full suite retains DST ambiguity and UTC archive controls, as well as a range ending at a genuine primary close.
- [Position API receipts](position-api-after.json) retain ten primary candles and eleven native clock positions, with and without a companion bar arriving at the terminal boundary. No primary candle is synthesized.
- [Selection before](selection-before.json) shows the original 0- and 5-bar prompts admitted to assessment on the reviewed implementation. The [corrected public API receipts](selection-after.json) return all ten selected bars, preserve partition and replay identities, write exactly one assessment, and retain its hash across API lifespan restart.
- [Blind chart Chromium receipts](selected-browser-after.json) include the actual prompt and assessment for the ten-row control, first-ten selection from 2,010 rows and the overlapping selection. The test reads the plotted candlestick series and verifies its full timestamp list.

Run the [receipt verifier](verify.py) with Python. The [public API probe](../../../scripts/probe_selected_review.py) runs against a supplied checkout with disposable databases. The backend regression also checks missing and damaged files, retrying the previously observed hash with zero new review steps, and a legitimately empty view under an earlier explicit plan cutoff.

## Implementation and verification

UTC position clocks are derived from the immutable replay's native clock and documented feed zone after validating the stored replay. The projection remains outside stored session bytes and identifiers. Unknown or ambiguous positions are displayed explicitly as unverified. Navigation and companion visibility continue to use the native clock.

The shared selection reader uses the repository's existing 100,000-row, 6,000-file and 128 MiB byte budgets. It verifies partition identities and checksums, reconstructs every selected timestamp exactly once, verifies the original OHLC digest, and applies as-of exclusions after reconstruction. It never treats a partial load as a complete selection.

The backend run passed 87 tests, including the previous 66 focused controls, snapshot, export, paper and integrated archive tests. The affected Chromium suite passed 21 tests. The final four terminal/checkpoint cases passed again after the last label change. TypeScript, production build and all 53 frontend unit tests passed. No assertions or tests were removed.

All evidence here uses recorded or controlled fixtures and disposable storage. No connected terminal or broker order was involved. Previously assessed prompts keep their immutable stored evidence. The PR description links both hosted workflows on the final delivery head.
