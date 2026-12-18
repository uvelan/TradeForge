# Methods and Strategies

Open **Learning Journal → Browse methods** in either workspace. Search by name, abbreviation, rule or rejection code. Filter by market and material. A **Lesson** has a definition, a worked synthetic case, a near miss, limits and availability. A **Reference** provides source metadata for inspection. Some references still need a complete explanation, demo or practice scenario. The coverage counts distinguish these two groups.

## Try these searches

| Search | Select | What to inspect |
|---|---|---|
| FVG | Fair value gap · FX | Compare the first candle's high with the third candle's low. Equal prices fail a strict bullish gap. Inspect the matching Indian pattern separately. |
| VWAP | Volume-weighted average price reclaim · India | Check the volume window, previous close and crossing condition. A price already above its reference can fail the crossing test. |
| CAPITAL_LIMIT | Paper reservations and shared risk limits | Include existing reservations before deciding whether another order fits. |
| NO_BOOK | Cash forward check | Compare a last trade with an observed, usable bid and ask. |
| PEER_MISSING | Closed bars and comparison symbols | Look for the required instrument at the same cutoff. |

The public reference inventory includes versioned builder rules, indicators, strategy variants, market settings and controls. **Method, revision and source** exposes the stable method ID, exact revision, source path, normalized source digest and available parameters. References from unfamiliar screens can still require manual review. The market filter includes shared material and excludes entries without a confirmed market. Clear filters to browse everything.

## Explain a decision without leaving the chart

Open an enabled indicator's settings and choose **Explain**. Close the lesson to return to the same settings. In the activity inbox, expand **Event evidence → Explain this decision**. A newly recorded decision with a curated lesson saves the original explanation inside the local research store. If an older event has no stored version, the panel identifies the material as a current reference. This preserves the distinction between the rule explained today and evidence available at the time.

Save reasoning, optional comma-separated mistake tags and a review date. **My notes** reopens the pinned version. The next edit creates a revision. A method can have a general note and a separate history for each linked event. If two tabs edit the same version, the later save is refused. Copy the unsaved draft and reopen the latest version before reconciling. Repeating an identical request returns the same receipt.

The method library and notes cannot submit trades, change holdings, change strategy settings or alter model scores. They are separate from the older Journal entry types and their Markdown export. Review dates are local metadata. No external reminder is scheduled. Protect the research database and its backups as private learner data.

## Rebuild and verification

Use the project Python environment with the locked frontend dependencies installed. From the repository root run `python -B -m scripts.build_method_index`, then `python -B -m scripts.build_method_index --check`. The scanner uses the [public Journal inventory](JOURNAL_INVENTORY.md) in temporary storage with MT5 disabled. It has no option for reading saved profiles. Only the public manifest and its source paths belong in the repository.

The packaged file `research_backend/app/method_index.jsonl` lets the terminal search without a Node process. Normalize line endings before hashing source files. Regenerate when changing public controls, method metadata or rule sources. Keep a published event lesson ID stable for its original meaning. A new rule or changed lesson needs an updated revision and verified examples.

Run the focused Python tests for method catalog, lessons and notes, plus the method-library browser cases. The migration rehearsal pins a simulated fill, stores two versions of its note at the same clock time and confirms retry and revision ordering. To roll back the UI, preserve all event envelopes, saved lesson versions and learner receipts together. Restoring an old build alone cannot create missing references for newer lessons.
