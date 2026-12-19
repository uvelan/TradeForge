# Agent trials

Open **Learning Journal → Browse methods → Agent trials**. Start with the synthetic FX example and expand a combination. Switch to India, remove the peer and filter unavailable results. Choose **Trial history** for locally recorded paper observations. This view is read-only.

## What is tested

A fixed M1 setup supplies a baseline. For the native FX gap and Indian cash trend rules, three optional conditions compare spread, movement and aligned peer direction. The grammar enumerates every subset. Each combination points to its one-filter omissions. A no-action trial anchors the comparison. Four negative controls exercise unsupported volume, an incompatible timeframe, contradictory directions and a duplicated definition. All 13 results, including rejections, belong to the same decision cutoff.

The synthetic FX setup has a 40-tick bid move and a five-tick spread. The baseline qualifies. A downward-moving peer blocks combinations that require agreement. With the peer removed those comparisons become unavailable. A missing peer is different from a negative result. Current quote activity is descriptive and cannot stand in for traded volume. External events stay unknown.

The exploratory FX limits are a spread of at most 15 ticks and an absolute move of at least 20 ticks. For cash they are two and three ticks. Study limits confer no execution permission. Every paper entry still requires an approved rule, risk gates and fresh evidence.

## Capture and recovery

The interactive supervised paper monitor attaches one ready snapshot per completed bar and instrument to its local receipt. It skips transient comparisons awaiting retry. The sample includes the first observed paper status, including holds and locked opportunities, and is separate from any later final outcome. Two Indian listings of the same ISIN share a parent opportunity. A peer is the first compatible distinct issuer in deterministic identity order within the same pool and cut. Unsynchronized inputs cannot confirm a signal.

A separate serial worker reads up to 12 receipts per pool at a time. The budget is 500 ms per pass and at most 32 variants per family. A stop or expired batch leaves the uncommitted source for retry. Complete source results and their cursor commit together. A fault in one pool leaves the other available. An incomplete snapshot or failed worker is visible in history. No execution waits for a trial result.

Reopening an entry recomputes the trials from the stored cut when the implementation digest matches. Changed implementations keep the original recorded results and display an archive warning. The private records have no generic report endpoint. A regression run uses disposable paper examples and an isolated PostgreSQL recovery profile.

To disable this release, pause new paper entries and reconcile remaining exposures, then revert the reviewed changes with a matching backup. Keep the original and research receipts. No broker connection, scheduled job, GPU service or external model is needed.
