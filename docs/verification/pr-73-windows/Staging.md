# PR #73 · Windows source staging

14 December 2026 · **Ready for the next verification cycle** · Checked against `b4e853ef01960cce6bac1b4ff6c52dd6f7b34132`

The Windows verification sources now reside on persistent NTFS storage outside TEMP, TMP and application storage. T10 and paired replay have separate copies of the research catalog and both M5 partitions. The original [Midnight staging loss](Diagnostics.md) remains unattributed. No consolidated suite ran during staging, so the [previous verification result](Verification.md) still stands.

## Verified inputs

Paths below are relative to the private staging root. Use the local `sources.ps1` to set process-local paths. Keep writable application data separate.

| Variable | Relative directory | Input files | Checks |
|---|---|---:|---|
| TRADEFORGE_T10_SOURCE_STORAGE | sources/T10 | 5 | Two pinned BID CSVs, catalog and both partitions |
| TRADEFORGE_COMPARISON_SOURCE_DIR | sources/Paired/research | 3 | Independent catalog and both partitions |
| TRADEFORGE_MIDNIGHT_QUOTES | sources/Midnight | 639 | MetaQuotes-Demo manifest and 638 partition hashes and row counts |

Both catalogs passed SQLite integrity and foreign key checks. The read-only readers verified 24 five-minute bars per symbol for EURUSD and GBPUSD from 13:00 through 14:55 UTC on 13 November 2026. Midnight partition metadata accounted for 108,131,985 ticks.

The 647 input files plus four locally generated SQLite sidecars make 651 staged files. All denied read-write opens and retained their hashes across the reader checks. The 649-entry original inventory includes operational sidecars and uses a different file layout. All original sizes, modification times and SHA-256 values matched before and after staging. Copies retain embedded market timestamps and use fresh filesystem dates. The private inventory records original modification times in nanoseconds.

## Integrity receipts

| Private inventory | SHA-256 |
|---|---|
| Approved originals | `a3f72a714b316f455394828fb9d820b75d3856ba246e24d2e353008b00a76387` |
| Staged inputs and sidecars | `12cc733d37c4875afb5f0da9b125505b468ea4dcae9f98b59482cab8c1351c9f` |
| Preserved evidence, scripts and locks | `6a941f856073e2ba5c5d240f79ce31e7461f9a834f3271474646c9e8e1cdc9f6` |

The existing dependencies matched the checked-in locks. Recheck lock compatibility with the next revision before reuse. Original archives, diagnostic scripts and provider data remain local.

### Reader log with the staging root masked

```text
All 651 hashes verified, file write handles denied
$STAGE\sources\T10\research SQLite [('ok',)]
catalog pins and M5 window verified ['EURUSD', 'GBPUSD']
$STAGE\sources\Paired\research SQLite [('ok',)]
catalog pins and M5 window verified ['EURUSD', 'GBPUSD']
EURUSD CSV pin and 24 observations verified
GBPUSD CSV pin and 24 observations verified
All 651 hashes verified, file write handles denied
Dependencies match current locks. Preserved archives and scripts match.
```
