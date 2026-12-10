# Independent expectation lock

The input is the existing controlled [December 9 paired receipt](../../mt5-time-review/independent/tradeforge-independent-legacy-61.json). The expected observation, bar checksums and stable event key come from that receipt. Native 12:29 is the final candle open. In December the known server runs two hours ahead of UTC. The market close is 10:30:00Z. The durable server receipt is 10:30:09Z.

1. A transition-time range around 10:30:00Z finds the confirmation. Knowledge cutoffs before 10:30:09Z omit it, including 10:30:08Z. Equality admits it.
2. A linked PNG saved with 10:30:01Z is refused without adding a row. At 10:31:00Z it saves and reopens. Eligible metadata and the detail view must agree.
3. At position 1 of the zero-based replay, the ordinary candle opens at 10:21Z. At position 9 the open is 10:29Z and the market close is 10:30Z. Saving position and a bookmark must retain their native index after reloading. The captured confirmation was still first observed at 10:30:09Z.
4. A completed signal-only plan must load the ten original candles on both lanes at the eligible cutoff. Their timestamp/OHLC records must reproduce the fixture checksums. Assessing the case and restarting must preserve the prompt hash. No fresh broker reads or broker orders are needed.

The public HTTP checks and Chromium visits run against disposable storage. Separate fixtures or retained archives must be identified explicitly.
