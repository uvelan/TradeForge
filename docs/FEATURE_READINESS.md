# Closed bars and peer readiness

Open **Data and practice → Instrument and feed check → Continuous observation → Check closed bars and comparison symbols**. The check uses the current plan for both markets. Choose a primary instrument, a bar length and the number of completed bars a method needs. Require up to three additional instruments as peers. Save a check to the activity inbox. Reopen **Event evidence → Open saved bar evidence** to inspect that same cutoff after later prices arrive.

The result describes the available history at the time of the check. It cannot authorize an entry. A strategy still needs its own conditions, valid prices, after-cost reward, capital and risk approval. This tool makes no provider requests and cannot start capture.

## Worked example · capture.readiness.v1

A method requires the last two one-minute bars for two instruments. The first window opens at 09:15 IST and the second ends at 09:17. The source overlap is two seconds.

1. At 09:17:01, the previous minute may still receive a correction. Its time window alone cannot prove that the bar is closed.
2. At 09:17:03, a fresh primary observation and sufficient cursor progress confirm that minute. Its closing bids were ₹100.00 and ₹100.20. The arithmetic mean is ₹100.10. If the second instrument only has one confirmed bar, the combined result still waits.
3. At 09:17:04, both instruments have two aligned bars, sufficient cursor progress and fresh prices. The input history is ready. The current partial bar is excluded.
4. At 09:17:15, with no subsequent quote, the latest observation is eleven seconds old. A new check blocks on freshness. The earlier assessment remains unchanged.

Try these times in the simulated exercise. For an actual recorded assessment, inspect the bid and ask lines, the underlying closing prices, the source sequence, observation age and receipt lag. A stale observation can retain a usable historical chart without being usable for a new entry.

## How prices become evidence

The recorder commits accepted observations, cursor, occurrence changes and incremental minute projections together. Each instrument has separate fixed-point bid and ask prices. Longer bars use the first open, highest high, lowest low and final close from complete contiguous minutes. Cash frames start on the official session grid, including after breaks. FX frames align to UTC with a weekly market boundary. A late start cannot turn an incomplete first minute into a full one. A file or database segment boundary does not reset the lookback.

Mean closing prices round once to the nearest scaled price unit, with a half unit rounded upward. A two-bar bid change is the second close minus the first. Spread uses the current ask minus the current bid. These are descriptive features. The displayed limits of 200 bars and 10,080 one-minute slots include room for the forming frame. They are storage bounds. A market session can be too short to supply the chosen lookback.

| Waiting reason | How to investigate |
|---|---|
| Primary or peer missing | Check the instrument list and comparison selection. |
| Waiting for source or transport degraded | Verify ownership, source identity, the current worker generation and actual feed health. |
| Warmup, missing bar, wait quote or wait overlap | Allow enough complete intervals and a later observation to confirm closure. |
| Gap, invalid book, off source or gaps truncated | Inspect the recorded events. Never substitute another provider or invent a close. A successful quiet MT5 poll alone does not indicate a lost connection. |
| Stale, late receipt or clock invalid | Inspect both observation and receipt times. A recent arrival can still contain an old quote. |
| Peer misaligned | Compare the actual bar boundaries of both markets. Frame durations alone cannot establish alignment. |
| Recovery required or stream behind | Preserve the recording and audit the underlying evidence. Start a new capture if a verified old stream exceeds the bounded recovery path. |

## Replay and recovery

A saved check pins the plan revision, evaluation clock, selected legs, stream sequences and publication checkpoints. A later correction creates new evidence. A timestamp or row sequence alone can be ambiguous when a publication repeats the same observations. Use the saved assessment ID to reopen a decision. Price-history publication timestamps use the writer clock. The checkpoint identifies the exact visible prefix.

The API uses one repeatable snapshot for all legs. A changed plan aborts publication. A missing or inconsistent index fails closed. Recordings from before index installation can reconstruct a bounded prefix from their own verified blocks, up to 50,000 rows and 5,000 publications. A new stream starts a fresh index. Preserve source blocks, checkpoints, cache and saved checks together. Before reverting code, stop rolling capture. Restart with a new stream after any unindexed writes so an older producer cannot silently extend a newer cache.

The [cache tests](../research_backend/tests/test_feature_cache.py), [alignment tests](../research_backend/tests/test_feature_readiness.py) and [API checks](../research_backend/tests/test_feature_checks.py) use synthetic sources. Provider availability, sustained throughput and the individual strategy families need separate verification.
