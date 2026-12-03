# Backtest boundary fixes

BE-F01 limits OHLC holding to exactly 12 candles by default, measured from the entry candle. The candle loop now admits the final complete holding window. The genuine 2026-11-16 Dukascopy EURUSD M1 BID SELL exits at the 01:45 candle close, −0.72R. Previously it used the 01:46 candle's later high for a −1.00R stop.

BE-F02 starts each breakout engine at the second source candle, which is the first candle with a predecessor. The genuine OHLC range beginning 00:02 UTC now takes its eligible 00:04 BUY and hits the target at 00:10 for +2R. The genuine 2025-11-13 tick range beginning 13:01 UTC now takes its 13:03:00.377 SELL and returns −1.7016R from independently calculated executable prices and costs. Its 670 inclusive quote IDs match the observed pages and the saved result reopens identically. The wider 13:00 range now admits a distinct earlier SELL. The initial tick retest asserted equality between the two ranges and failed on this newly eligible trade. The final retest verifies the audited 13:01 range against the raw quotes.

New saves record backtest engine version 2. Previously saved version-1 calculations remain immutable and readable by their original checksum IDs. The recorded-quote ordering version stays unchanged.

| Check | Command | Outcome |
|---|---|---|
| Focused and connected backend tests | .\.venv\Scripts\python.exe -m pytest -q -ra -p no:cacheprovider research_backend/tests/test_backtest_boundaries.py research_backend/tests/test_tick_replay.py research_backend/tests/test_audit_regressions.py research_backend/tests/test_workflows.py research_backend/tests/test_workspace_tools.py | 35 passed, 0 failed, 0 skipped in 18.11 s. [Log](pytest-backtest-fix.txt) |
| Genuine OHLC boundaries | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.backtest_fix_ohlc | Exit 0. [Probe](backtest_fix_ohlc.py) · [Receipt](backtest-fix-ohlc.json) |
| Genuine tick opening, quote pages and persistence | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.backtest_fix_tick | Exit 0. [Probe](backtest_fix_tick.py) · [Receipt](backtest-fix-tick.json) |

