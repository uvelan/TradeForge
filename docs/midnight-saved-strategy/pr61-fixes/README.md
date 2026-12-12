# PR #61 review fixes

[PR #61](https://github.com/uvelan/TradeForge/pull/61) contains the final delivery head, hosted check results and live preview links. The reviewed head was `cc9b43651ee0bb94365efee64f1ce92a3b1ebbb3`. The backend corrections were committed at `d566c7384c02d7c3e5b05ab574dc63a6c96cfa6b`. The final production commit, `81cd4e7e6b57bd2109ca127482acf0802b294828`, also restores the instrument and date selectors on session reopen. Later commits contain acceptance tests and evidence.

| Finding | Owner verification |
|---|---|
| Saved calendar after rotation | Reopen calendar A’s saved GBP/USD decision directly and through the saved plan after installing B and restarting. Both return the original frame. An uncached session on the old version uses A, the new version can bind B, and removing A returns HTTP 409. [Before/after API responses](independent-api.json) |
| Structural invalidation | For the synthetic short, compare entry 1.33040 with the completed M3 bid close strictly above either the far gap edge 1.33076 or sweep high 1.33100. The buffered protective stop is 1.33105. The long comparison uses strictly below. The plan records pending cancellation and the open-position exit. [Before](plan-before.json) · [After](plan-after.json) · [Reopened plan](browser/reopened-strict-plan.png) |
| Sessions with zero candidates | Inspect a saved strict run for each of the three dates in the [browser walkthrough](browser/README.md). The full session shows the source, bar and quote counts, first missing M3 bar when available, and costs. Selecting a decision shows coverage available at its cutoff. |
| Verified provenance | A byte-identical move preserves the historical run, case, candles and digest. The registered synthetic manifest displays as a fixture. Changed or unregistered bytes display as unrecognized. Old path-derived run IDs still resolve. If the old label conflicts, readback exposes the recorded and verified labels. A reopened plan retains its stored source evidence and revisions alongside the verified classification. [Relocation](browser/relocated-readback.json) · [Changed manifest](browser/unrecognized-browser.json) · [Legacy database upgrade](independent-api.json) |
| Generated UTF-8 | Compare journal titles and headings, pre-trade export text and events, and plan labels in the [before](plan-before.json) and [after](plan-after.json) HTTP captures. The export round-trips non-ASCII operator text. [Plan and export reproduction](plan.md) |

## Historical parity

The public saved-strategy API evaluated the original MetaQuotes-Demo partitions on the corrected backend at `d566c73`, using a fresh database. The verifier checked the frozen receipts and used their ledgers only to compare the resulting IDs, timestamps, gates, prices, bid/ask lifecycle and full-precision returns. The [report](parity/parity.json) contains input digests, counts by pair and split, version IDs, and write counts. Each configuration below links every session and case to its saved run ID and frozen-field digest.

| Configuration | Pair-sessions | Case comparisons | Result |
|---|---:|---:|---|
| Strict, archived | [522](parity/strict-approved-sessions.jsonl) | [1,895](parity/strict-approved-cases.jsonl) | 957 clears, 36 blackouts, 902 unknowns, 22 armed, one structural proposal, zero orders. Return unavailable. |
| Strict, absent | [522](parity/strict-control-sessions.jsonl) | [1,895](parity/strict-control-cases.jsonl) | All 1,895 candidates blocked by missing calendar evidence. |
| Baseline, archived | [522](parity/baseline-approved-sessions.jsonl) | [1,893](parity/baseline-approved-cases.jsonl) | 110 orders, 93 closes. Holdout recorded 10 wins and 18 losses, totaling −1.034739587R. |
| Baseline, absent | [522](parity/baseline-control-sessions.jsonl) | [1,893](parity/baseline-control-cases.jsonl) | Same order, close and holdout figures. |

The [June 8 historical rejection](restart-historical.json) offers 18 reward points for 44 points of risk. The 0.4091R proposal fails the 1.5R floor and returns HTTP 409 on draft. The [June 12 replay and development exit readbacks](reference-samples.json) check all three reference charts and preserve the original 5.092-second quote delay. The [qualifying GBP/USD Trade Plan](restart-fixture.json) uses generated quotes. All historical evaluations carry `HISTORICAL_SIMULATION` authority.

## Reproduce

From the repository root on Windows, use the locked environment and the complete original quote archive. Choose a fresh storage directory. The focused tests include the public restart, old recorded label, equality boundaries in both directions, plan revisions and Unicode exports.

```powershell
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
$db = Join-Path $env:TEMP ('pr61-parity-' + [guid]::NewGuid())
$out = Join-Path $env:TEMP ('pr61-proof-' + [guid]::NewGuid())
& $py -m pytest -q -p no:cacheprovider research_backend/tests/test_midnight_pinned_sources.py research_backend/tests/test_saved_midnight_strategy.py research_backend/tests/test_midnight_plan_thesis_and_utf8.py research_backend/tests/test_midnight_strategy_plan.py
& $py -m scripts.verify_saved_midnight --data $q --reference docs/midnight-fvg/v2 --out "$out/parity" --storage $db
& $py -m scripts.verify_saved_midnight_samples --data $q --storage $db --parity "$out/parity" --out "$out/reference-samples.json"
```

The [browser evidence](browser/README.md) includes exact build, unit and Chromium commands. The [independent predictions](independent-lock.md) were committed at `f0cd531` before the repairs were committed. The [independent verification](independent-verdict.md) records the reviewed SHA, reproductions and limitations. The PR body identifies the final evidence commit and links the hosted checks on that head.
