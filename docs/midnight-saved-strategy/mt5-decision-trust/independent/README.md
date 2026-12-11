# Independent review of MT5 snapshot clocks and paper entries

**The independent review passed on [7aa4b65](https://github.com/uvelan/TradeForge/commit/7aa4b65e2e198a5adc476c6873b8b5b047430591).** The receipt verifier passed on both clean checkouts and on the database upgrade.

The public API admitted both reported requests on [28ac322](https://github.com/uvelan/TradeForge/commit/28ac322c2c705690700a2b1f2228a5c16db9db1f). The [baseline receipt](before.json) includes the matching PNG payloads, submitted times, downloaded ZIP manifest, archived confirmation, paper fills, immutable plan identities and write counts for each call.

| Public operation | Reviewed commit | Corrected commit |
| --- | --- | --- |
| Submit the same EURUSD M1 chart with its native 12:30 close and the linked confirmation | The true 10:30 UTC close returned 409. Changing only the UTC field to 12:30 returned 201 and authorized a ZIP containing `SMT_CONFIRMED` at 12:30 UTC. | Both requests return 409. The unlinked candle saves, reopens and exports at 10:30 UTC with its replay reference. A UTC-only snapshot at the 10:30:09 observation also exports with the confirmation. |
| Submit 1,000 EUR paper entry at 10:30:09 with plan cutoff 10:29:59 and a chart containing the bar that closed at 10:30 | Export returned 422. Paper entry returned 200 and wrote a fill. | Export returns 422. Paper entry and retry both return 409 with zero writes. At the 10:30:09 plan boundary the export succeeds, the first later quote at 10:30:10 fills 1,000 EUR and the retry returns the same fill ID. |

[The corrected receipt](after.json) records the identical original MT5 fixture and BI5 source pin in fresh storage. [The upgrade receipt](upgrade.json) opens the reviewed version's disposable database with the corrected code. A new export using the inconsistent historical snapshot is rejected. The existing ZIP, PNG and raw snapshot metadata retain their checksums. A retry of the original paper entry returns the original fill, and closing the existing position at the next eligible quote brings the position to zero.

Two additional corrected controls exercised direct and chart-only signal references. The direct case used the original MT5 confirmation. The chart-linked case used a separate controlled archive transition and two imported EURUSD/GBPUSD M1 BID lanes, with the direct plan reference empty. Both rejected an early cutoff with zero paper writes and filled exactly 1,000 EUR at equality.

## Inputs and reproduction

- The December 9 EURUSD/GBPUSD M1 [original recorded fixture](../../mt5-time-review/independent/tradeforge-independent-legacy-61.json) contains event `f1487505691371573a4dc931cc04a5fe1f184c3585974202e3c116650ae50108`. The 12:29 native candle opened at 10:29 UTC and closed at 10:30 UTC. The original confirmation receipt was recorded at 10:30:09 UTC.
- Paper fills use the eight controlled BI5 ticks from `test_package_and_paper`, imported with the production importer. The paper entry uses registered EURUSD M1 BID evidence, a 1.12000 planned entry, a 1.11900 stop and a 1.12200 target. The first eligible ASK was 1.12004. The capture review and the local paper ledger require no connected terminal.
- [The probe](probe.py) runs from outside each clean detached checkout. Each fresh run requires an unused storage directory. Run `probe.py REVIEWED BASE_STORAGE before.json` and then `probe.py CORRECTED FIXED_STORAGE after.json --replay-proof`. Run `probe.py CORRECTED BASE_STORAGE upgrade.json --upgrade before.json` to check the existing records across the upgrade. Use the Python environment with TradeForge's backend dependencies. [The comparison verifier](verify.py) checks the committed receipts, including response contents, per-request database and filesystem counts, receipt equality and package hashes.
