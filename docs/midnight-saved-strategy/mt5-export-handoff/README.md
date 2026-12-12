# Frozen chart and plan evidence

Reviewed [8abcb3a](https://github.com/uvelan/TradeForge/commit/8abcb3a82e729369e852887a12a49012d49afefa). Corrected in [c42b379](https://github.com/uvelan/TradeForge/commit/c42b379011459b36029fe1770b69fd212e67de41). The [independent review](independent/README.md) includes the [original responses](independent/before.json) and [corrected responses](independent/after.json) for each case.

| Finding | Reproduction on reviewed code | Result on corrected code |
| --- | --- | --- |
| Pre-trade ZIP | A confirmation available at 10:30:09Z passed a plan frozen at 10:30:01Z through its snapshot. A direct reference also passed an earlier attached chart. | Both requests return 422 with zero new package rows, ZIPs and pending files. At equality the PNG, original metadata, signal JSON and component hashes are present. Two distinct revisions get separate files and manifest paths. |
| Market Terminal plan handoff | The December 9 EUR/USD M1 candle opens at 12:29 broker time, or 10:29Z. The chart snapshot froze at 10:30Z, while a submitted plan for the same candle persisted 12:30Z. | The draft, POST and saved version use 10:30Z with and without a snapshot. The native plotted candle, checkpoint and replay ID are unchanged. The confirmation still requires 10:30:09Z. |

## What to inspect

The independent ZIP receipts include the response, package write counts, archive member names and digests, manifest, PNG metadata and individual signal payloads. The successful boundary uses the historical evidence time in `knowledge_cutoff_utc`. `generated_at` dates the package assembly. Existing immutable packages and source receipts are untouched.

The [terminal comparison](terminal-runs.json) includes the reviewed and corrected ordinary winter replay, saved recorded replay, summer clock and a corrected UTC archive control. It records actual plan POST bodies and stored versions. The [Chromium regression](../../../frontend/recorded-clock-e2e/terminal.spec.ts) checks the plotted native candle and bookmark, the inspector cutoff and the saved PNG, and blocks both frozen actions on an undocumented broker. The [export regression](../../../research_backend/tests/test_frozen_plan_exports.py) also covers missing proof, later invalidation or correction, legacy clocks and a chart containing later evidence.

The [original four-journey rerun](prior-controls.json) covers as-of search, paper and direct export, linked snapshot save and reopen, recorded replay with bookmarks, and signal-only decision review after restart. Run `python docs/midnight-saved-strategy/mt5-export-handoff/verify_controls.py` to apply the original assertions to this receipt. The earlier seasonal and archive receipts remain in the [previous evidence directory](../mt5-cutoff-review/independent/README.md).

## Verification scope

The original M1 fixture is the [December 9 EUR/USD and GBP/USD capture](../mt5-time-review/independent/tradeforge-independent-legacy-61.json). The seasonal, undocumented-broker and UTC archive cases are controlled variants. All runs used disposable databases and local HTTP endpoints. No current broker connection, quote-freshness claim or order was involved. The earlier connected-terminal evidence belongs to the run on `0f62a4b` published at `95cb403`.

The focused backend run passed 46 tests. Frontend unit tests passed 53 tests. TypeScript and the production build passed. Chromium passed eight recorded-clock tests and both MT5 clock tests, including the plotted confirmation marker. The PR body links the full Windows workflow results for the final pushed revision.
