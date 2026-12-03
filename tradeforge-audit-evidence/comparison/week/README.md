# Positive prior UTC week and recorded-arrival availability

## Prior UTC week

The read-only MT5 import route returned 1,000 H1 candles per symbol for EURUSD and GBPUSD. It wrote to an isolated temporary catalog and assigned BID from the instrument chart mode. The [redacted import receipt](mt5-imports.json) preserves market rows, immutable partition IDs, SHA-256 and redacted feed identifiers. No broker or account credentials, orders, quotes for execution, or account balances were recorded. Both partition hashes were verified against the encoded files before decoding.

The app declares the broker bar timestamp policy unknown. For each symbol, the audit compared changes in hourly closes against checksum-verified Dukascopy BID H1 closes independently derived from the last M5 close of each hour. Nine offset candidates were tested from minus four to plus four hours. EURUSD correlation was 0.999329 at plus two hours across 184 paired returns, compared with −0.022174 at zero. GBPUSD correlation was 0.997577 at plus two across 186 pairs, compared with −0.045664 at zero. Both shifted feeds independently reproduce the calendar's 120-hour FX session grid. The [sealed calibration and case requests](sealed-expectations.json) record every coefficient, source extent and price-extreme candle. The calibration is specific to this overlapping week. MetaQuotes documents UTC for rates returned by its API, so the observed plus-two-hour labeling matters for this broker input. [MQL5 rates documentation](https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py) · [TradeForge read-only adapter](../../../research_backend/app/market.py)

On the independently normalized data, the previous UTC week from Nov 9 00:00 through Nov 16 00:00 has 120 of 120 scheduled H1 slots in both symbols. The view uses a Monday-to-Monday UTC calendar week with the FX closure applied. That range contains 118 slots from Monday through Friday and two from the following Sunday 22:00–24:00 reopening.

| Symbol | High | High source open UTC | Low | Low source open UTC |
| --- | ---: | --- | ---: | --- |
| EURUSD | 1.12514 | Nov 10 08:00 | 1.10195 | Nov 15 23:00 |
| GBPUSD | 1.34594 | Nov 10 08:00 | 1.32050 | Nov 13 17:00 |

The normalized response releases coverage and extrema at Nov 16 00:00, with the first line sample anchored to the 00:00 candle and visible at its 01:00 close. The next sample is available at 02:00. At Nov 15 23:00 the target week is still open. The same cases with as-imported broker labels return SCHEDULE_MISMATCH and no confirmed lines for the target week. All 16 comparisons match. This validates calculation from externally calibrated MT5 bars submitted to the engine. TradeForge's normal MT5 import preserves unadjusted timestamps, and this audit did not establish a supported in-product normalization workflow or a chart render from the normalized data. [Response evidence](observed.json) · [Calendar source](../../../research_backend/app/indicator_coverage.py)

The first sealed calculation interpreted the target as a complete Sunday-to-Friday FX trading session, omitting two valid Sunday hours from the product's UTC week. This produced two low-level differences for EURUSD. The observed 1.10195 low is on the genuine Nov 15 23:00 UTC candle and belongs to the documented UTC week. Both original [expectations](first-run/sealed-expectations.json) and [HTTP comparison](first-run/observed.json) are preserved. The corrected calculation specifies both purposes explicitly and verifies the 120-slot UTC week coverage as well as line values and release. The original temporary catalog was removed after its process exited.

## Recorded-arrival availability

Read-only metadata scanning covered 84 local SQLite catalogs with an arrival-manifest table. Six manifests were found, all Dukascopy EURUSD or GBPUSD M1 BID with epoch-second scope 0–1740 in 1970. There are zero arrival observations for the matched Dukascopy EURUSD/GBPUSD M5 BID Nov 13 2026 window. The only nonempty write-ahead log in the scanned scope was inspected on a disposable copy of its catalog and added no manifests or matching arrivals. No observation payloads, account information or journal content were queried. This leaves the earlier strict recorded SMT calculation indeterminate on genuine data. [Catalog metadata](arrival-metadata.json) · [Write-ahead log metadata](arrival-wal-metadata.json)

## Reproduction

~~~powershell
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/week/collect_mt5.py
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/week/calibrate.py
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/week/observe.py
~~~

The first command refreshes against the current MT5 terminal and can change the last 1,000-bar extent. Begin at the second command to use the preserved receipt. The last command needs the isolated local chart server on port 8367.

