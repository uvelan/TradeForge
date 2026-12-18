# Learning Journal inventory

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

A control row groups source declarations. Repeated, dynamic or ambiguous controls can carry `settings.needsReview`. Confirm labels, loops, custom wrappers, keyboard shortcuts and conditional visibility in an operator walkthrough. Runtime-only messages and dynamically composed rejection codes need additional mappings.

The first scan of this revision found 1,823 targets including 28 chart indicators, 18 drawings and 1,307 control groups. Of those groups, 453 require manual review. Twenty-nine targets have some linked material. No complete lessons are certified by this baseline. Use the current report for counts as features change.

## Optional private strategy coverage

By default the inventory uses only repository sources. For custom strategies use a fresh, disconnected portable restore and its matching, trusted backup manifest from the [restore procedure](postgresql.md). Keep both separate from any active profile. Never start the API against that copy.

```powershell
python -B -m scripts.journal_inventory --profile $restored --manifest "$backup\tradeforge-backup.json"
```

The scanner rejects default and configured active storage roots, terminal control directories, SQLite sidecars, linked database paths, marker files and mismatched store hashes. It checks both database hashes before and after projection. These checks require an unused restore and cannot identify every arbitrary process with an open file handle.

Only the FX version IDs, cash rule IDs, daily RULE IDs and their revision and venue metadata are projected from immutable SQLite. This includes archived versions. Names, symbols, notes, strategy definitions and credentials do not appear. Each saved version needs a separately reviewed example. The optional `profile` section is separate from source coverage. Use `--json` to retain a private snapshot, then `--compare` against it for separate saved-version changes. The summary shows only counts of private additions, removals and changes. The private JSON report includes their IDs under `profile.changes`. Keep identifiers and reports outside tracked files.

## Focused verification

```powershell
python -B -m pytest -q tests/test_journal_inventory.py tests/test_journal_profiles.py
npm.cmd --prefix frontend run test -- src/journalInventory.test.ts
```

The Python checks compare registered methods to discovered IDs, exercise changed and missing rows, reject orphan examples and check synthetic case arithmetic. The frontend tests check semantic identity, unresolved declarations, malformed input and real source discovery. Full lesson, chart playback and live-binding acceptance remain separate checks.
