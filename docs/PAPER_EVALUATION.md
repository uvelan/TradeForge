# Paper strategy evaluation

## Reading a decision

Open Data and practice, then Paper trading controls. Expand **Last strategy check** for a symbol. The timestamp is the end of the closed one-minute candle in UTC. The batch reference connects instruments that shared an evaluation. The symbol reference fingerprints the individual result and its input pin. These short references are for comparison. Full SHA-256 digests are in the local paper receipt.

The panel retains the last completed comparison while prices move. A selected signal still needs independent risk, cost, eligibility, position and quote checks. Current status and attempts show what actually happened. A blocked reservation cannot count as a win.

Only the configured, pinned rules can reach the interactive paper desk. The FX gap template needs three closed candles on a supported pair. The Indian cash trend template needs seven and is long-only. The Journal compatibility report explains other versions and exclusions. The saved research definitions and the controlled spread, movement and peer studies have no paper execution permission.

## Worked synthetic comparison · M1_PAPER_V1

Assume an eligible bullish FX gap and a spread of five price units. A baseline and a copy with the same parameters share one feature result and one rule result. A third study requiring a spread of at most two uses the same feature and a second rule result. It returns SPREAD_FILTER. The copy adds no vote. The unfiltered definition advances to risk screening once.

If a required peer was assessed even one millisecond later, the comparison abstains with PEER_MISALIGNED. If a worker misses its deadline, TIMEOUT blocks the affected instrument for that candle. An invalid result or a conflict also abstains. EXCLUDED rows are disabled. A completed comparison with no qualifying setup is NO_SIGNAL.

To reproduce offline, run the focused tests in `research_backend/tests/test_strategy_dispatch.py`, `test_evaluation_pool.py` and `test_strategy_arbitration.py` with a disposable profile. Fixtures include simultaneous FX and India decisions, a stale quote, a pause during evaluation, a protective exit before a timed-out comparison and every permutation of six completions.

## Boundaries and recovery

- The interactive worker uses two threads with sixteen total queued and running slots. A comparison admits up to four instruments and 64 study rules. The default 150 ms deadline covers scheduling and result publication. A late callback retains its slot until it returns. Only bounded local calculations belong here.
- Workers read copies. Feature sharing ends with the batch. No mutable account, provider or database handle reaches a callback. The controller independently verifies actionable native signals against their sealed bars before writing.
- Conflicting aliases, conflicting sides or incomplete required computations block selection. Lower priority numbers come first, with a definition digest tie-break. Eligible instruments sort by candle time, priority and instrument identity within each currency pool.
- Existing exposure receives protection before comparisons. The writer rechecks owner, session, input pin, policy revision, pause and shutdown. Changed inputs require a fresh comparison. Completed bar decisions survive restart.
- Pause paper trading to cancel pending entries and continue protecting positions. Keep observation available for exits. Revert the release only with reconciled paper state and a matching backup. No broker operation, external model or automatic activation is included.
