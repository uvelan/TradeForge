# Learning Journal inventory

For the searchable library and private lesson history, see [Methods and Strategies](METHOD_LIBRARY.md).

Run from the repository root with the project Python environment, Node 24 and locked frontend dependencies installed. The generator uses an isolated temporary profile and disables the MT5 import. It never launches the application, starts a broker, reads account records or changes the learner's notes.

```powershell
python -B -m scripts.journal_inventory
python -B -m scripts.journal_inventory --json | Set-Content -Encoding utf8 journal-before.json
python -B -m scripts.journal_inventory --compare journal-before.json
```

The first command prints counts. The second saves a complete machine-readable snapshot. Run the third command after a source change to list added IDs, disappeared IDs and changed method metadata. Keep generated snapshots with local verification evidence. The digest covers the inventory entry's declared contract. Changes inside an evaluator that leave its metadata unchanged still require code review.

## Reading a row

- `id` names the method and scope. For example, `indicator.fair_value_gap`, `drawing.fvg` and `watch.kind.fvg` are distinct. Changes to a label on a control with the same semantic binding keep its ID.
- `source`, `market`, `label`, `settings` and a version where available identify the implementation. Schema-specific capabilities and historical variants keep separate IDs. Unsupported capabilities remain visible for teaching their limitations.
- `glossary`, `examples` and `practice` reference initial materials. Existing Coach cards and the blind SMT exercise keep their original keys. The seven connected-market prompts provide partial content without promising a scored exercise.
- `missing` lists unverified lesson requirements. A glossary entry or question alone cannot satisfy all requirements. A missing live binding can mean a research-only method still needs an explicit applicability decision.
- The four synthetic examples cover gap geometry and reward after costs, an Indian VWAP reclaim with two exits, a split-adjusted valuation, and an abstention followed by alternative outcomes. They supply fixture inputs for future guided demos. They carry no live order authority.

Example B uses the cash engine's five preceding one-minute bars. Their volume-weighted typical prices give ₹101.25. The fifth close at ₹101.00 is below that level. The sixth bar closes at ₹101.50 with sufficient volume and qualifies for a bullish reclaim. Changing the fifth bar to close at ₹101.40 while preserving the same reference VWAP removes the cross. The subsequent two exits illustrate partial-sale arithmetic. The daily win lock still needs an executable example.

## Source coverage and open work

The backend scanner reads the chart catalog, schema 1 and 2 builder capabilities, schema 3 Midnight variants, CRT research modes, recording rules, risk and execution fields, daily methods and cash filters. It extracts static outcomes from selected engines and supplements them with named concepts in `scripts/journal_examples.py`. The frontend script uses the TypeScript parser for drawing tools, workspaces, CRT controls and JSX controls.

A control row groups source declarations. Repeated, dynamic or ambiguous controls can carry `settings.needsReview`. Confirm labels, loops, custom wrappers, keyboard shortcuts and conditional visibility in an operator walkthrough.

### Alerts and decision reasons

- `alert.notice.*` groups lab notices by kind. The scanner reads Python notification calls and the SQL trigger definitions in the repository. `alert.event.*` identifies each event in the paper and forward notification filters. Recording conditions have their own `watch.kind.*` entries. `alert.price.*` follows the desk's price edge schema. SMT confirmation, daily crossings, quote divergence and performance deterioration have curated entries.
- `outcome.*` includes rejection reasons, positive outcomes, statuses and engine events. For example, `outcome.markets.forward.no_book` identifies a missing usable book. The scanner follows specific argument positions, fields, literal alternatives and selected gate tables in `scripts/journal_outcomes.py`. A repeated code in two engines has two entries.
- `guard.*` covers selected validation messages. For example, `guard.portfolio_risk.spread_cap_exceeded` comes from the sizing error passed into a paper rejection. Its identifier derives from the message and can change when the wording changes. The simulator reports the original text.

This scan does not exercise delivery. Dynamic provider messages, computed or interpolated reasons, silent early returns, generic validation failures and new producer conventions need manual review. When a new source emits a rejection or alert, add an extraction rule or curated entry and a representative fixture. Never copy account or provider payloads into an example.

The initial expanded scan found 2,461 targets including 28 chart indicators, 18 drawings and 1,624 control groups. Of those groups, 435 require manual review. Twenty-nine targets have some linked material. No complete lessons are certified by this baseline. Use the current report for counts as features change.

Use the isolated browser profile to run `e2e/journal-inventory.spec.ts` from the frontend. The walkthrough checks all ten primary menu destinations in FX, NSE and BSE, plus eight FX terminal panels. The Playwright attachment reports visible control counts and possible missing captions by screen. It records neither values nor notes. The label heuristic can miss ambiguous names. Revisit the flagged declarations with the relevant settings and permissions before certifying a lesson. A screen visit alone grants no lesson credit.

## Optional private strategy coverage

By default the inventory uses only repository sources. For custom strategies use a fresh, disconnected portable restore and its matching, trusted backup manifest from the [restore procedure](postgresql.md). Keep both separate from any active profile. Never start the API against that copy.

```powershell
python -B -m scripts.journal_inventory --profile $restored --manifest "$backup\tradeforge-backup.json"
```

The scanner rejects default and configured active storage roots, terminal control directories, SQLite sidecars, linked database paths, marker files and mismatched store hashes. It checks both database hashes before and after projection. These checks require an unused restore and cannot identify every arbitrary process with an open file handle.

Only the FX version IDs, cash rule IDs, daily RULE IDs and their revision and venue metadata are projected from immutable SQLite. This includes archived versions. Names, symbols, notes, strategy definitions and credentials do not appear. Each saved version needs a separately reviewed example. The optional `profile` section is separate from source coverage. Use `--json` to retain a private snapshot, then `--compare` against it for separate saved-version changes. The summary shows only counts of private additions, removals and changes. The private JSON report includes their IDs under `profile.changes`. Keep identifiers and reports outside tracked files.

## Focused verification

```powershell
python -B -m pytest -q tests/test_journal_inventory.py tests/test_journal_profiles.py tests/test_journal_outcomes.py
npm.cmd --prefix frontend run test -- src/journalInventory.test.ts
```

The Python checks compare registered methods to discovered IDs, exercise changed and missing rows, reject orphan examples and check synthetic case arithmetic. The frontend tests check semantic identity, unresolved declarations, malformed input and real source discovery. Full lesson, chart playback and live-binding acceptance remain separate checks.
