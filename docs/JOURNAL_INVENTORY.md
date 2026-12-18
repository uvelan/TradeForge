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

## Source coverage and open work

The backend scanner reads the chart catalog, schema 1 and 2 builder capabilities, schema 3 Midnight variants, CRT research modes, recording rules, risk and execution fields, daily methods and cash filters. It extracts static outcomes from selected engines and supplements them with named concepts in `scripts/journal_examples.py`. The frontend script uses the TypeScript parser for drawing tools, workspaces, CRT controls and JSX controls.

A control row is a group of declarations, not a guarantee that a screen has been exercised. Repeated, dynamic or ambiguous controls carry `settings.needsReview`. Confirm labels, loops, custom wrappers, keyboard shortcuts and conditional visibility in an operator walkthrough. Resolve user-created strategies locally at the time of use. Private strategies are outside this source snapshot. Runtime-only messages and dynamically composed rejection codes need additional mappings.

The first scan of this revision found 1,823 targets including 28 chart indicators, 18 drawings and 1,307 control groups. Of those groups, 453 require manual review. Thirty targets have some linked material. No complete lessons are certified by this baseline. Use the current report for counts as features change.

## Focused verification

```powershell
python -B -m pytest -q tests/test_journal_inventory.py
npm.cmd --prefix frontend run test -- src/journalInventory.test.ts
```

The Python checks compare registered methods to discovered IDs, exercise changed and missing rows, reject orphan examples and check synthetic case arithmetic. The frontend tests check semantic identity, unresolved declarations, malformed input and real source discovery. Full lesson, chart playback and live-binding acceptance remain separate checks.
