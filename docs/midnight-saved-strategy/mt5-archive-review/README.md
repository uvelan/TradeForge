# Saved MT5 clocks and new blind assessments

The reviewed head is [ffa403c](https://github.com/uvelan/TradeForge/commit/ffa403ce562f45ca4ae9bee6d8a9c908dd48f1b7). The corrections are in c6b8b9a and 6b54f4c.

| Finding | Correction |
| --- | --- |
| Saved MT5 terminal replay used native broker labels as UTC | The importer-derived MetaQuotes-Demo feed mt5-34f7bdfcb4b6 resolves through the documented Helsinki clock. Replay, attached or unattached plan, reopened chart and export use 10:30 UTC for the original 12:30 native close. Both quick and saved-range replay retain their native positions. |
| A historical inconsistent snapshot authorized a new blind assessment | Before building a new prompt, the server applies the snapshot clock validator. Opening, assessment and retry return 409 with zero steps and no lanes for the inconsistent snapshot. Previously assessed prompts continue to use their original immutable payload and hash. The UI identifies a saved assessment as retaining its original prompt. |

## Evidence and controls

The [independent review](independent/README.md) contains clean-checkout Chromium runs, before/after submissions, saved plan fields, downloaded ZIP manifests, replay identities, PNG hashes, blind-review requests and counts of review steps. It recreates the bad snapshot on 28ac322, reproduces the blind assessment on ffa403c, and verifies the corrected code against the same disposable storage.

Sixty-six focused backend tests passed, covering the previous 60 controls, the decision-review suite and three new archive/review regressions. Fourteen recorded-clock Chromium tests passed, including both saved MT5 plan paths, winter and summer clocks, an undocumented feed, an ambiguous native time, saved-range replay, live MT5 fixture replay, recorded-signal replay and a UTC Dukascopy control. TypeScript, production build and all 53 frontend unit tests passed. The previous early paper rejection and equality fill with idempotent retry stayed green.

The native bars, partition and replay IDs are preserved. Display projection is excluded from the stored quick-replay identity. A legacy saved snapshot can acquire a derived UTC boundary only by verifying every plotted lane against its original partition pins and bar digest. Unknown clocks, damaged evidence and lanes extending beyond the cutoff are rejected for new export or assessment. Raw metadata and PNG access remain available. Read-side projection does not rewrite old snapshot rows or issued packages.

The independent receipt includes exact-observation controls at 10:30:09 UTC for a valid linked snapshot and a signal-only plan. Both can be assessed. An already assessed historical prompt survives restart unchanged and is distinguished from a new validated prompt.

All MT5 results use the original recorded December EURUSD/GBPUSD M1 fixture or controlled seasonal variants. No connected terminal or broker order was involved. The PR description links both hosted workflows on the final pushed head.

## Full-suite compatibility correction

The first hosted run on 8cb7833 found an older London replay whose request metadata is empty. The new read-side projection assumed the request contained a source. The unchanged test reproduced the KeyError locally. Replay projection now obtains the source from the market when the original request omits it. The original stored bytes and replay identity remain unchanged. The PR records the successful final workflows on the follow-up commit.
