# Rolling Candle Range Theory

All 36 sealed HTTP comparisons matched. The test uses EURUSD M5 BID candles from Dukascopy feed dukascopy-web-m1-v1 on November 13, 2026 UTC. It compares rolling capacities two and three with a fixed UTC anchor and a clipped-history near miss. The [sealed expectations](sealed-expectations.json) carry the exact case requests and genuine closed source rows, and the [hash](seal.txt) records the independently sealed copy. The [HTTP results](observed.json) capture engine payloads and normalized event comparisons. [Source provenance](../../analyst/provenance.json)

The independent oracle aggregates a reference H1 range only after all 12 aligned M5 constituents close. At release, it derives the high, low, opening and closing prices, midpoint and availability. The absolute penetration threshold is 0.01, greater than the entire sampled span. This holds sweep transitions constant while exercising chronological replacement and ensures that subthreshold wick penetrations cannot produce sweep events. The response pages are complete at every tested cutoff.

| Cutoff UTC | Rolling cap 2 | Rolling cap 3 | Fixed start 00:00 | Clipped first hour, cap 2 |
| --- | --- | --- | --- | --- |
| 00:55 | No reference | No reference | No reference | No reference |
| 01:00 | 00:00 | 00:00 | 00:00 | No reference |
| 02:55 | 00:00, 01:00 | 00:00, 01:00 | 00:00 | 01:00 |
| 03:00 | 01:00, 02:00 | 00:00, 01:00, 02:00 | 00:00 | 01:00, 02:00 |
| 04:00 | 02:00, 03:00 | 01:00, 02:00, 03:00 | 00:00 | 02:00, 03:00 |

The active-reference entries show H1 opening time. The clipped-history request begins at 00:05 using genuine rows throughout, so its completed first hour has 11 of 12 constituents and produces no reference. The first complete hour in that input becomes active at 02:00. With cap two and the full grid, the 02:00 reference evicts 00:00 at the 03:00 release, and the 03:00 reference evicts 01:00 at the 04:00 release. Cap three first evicts 00:00 at the 04:00 release. Each eviction produces an EXPIRED revision with REFERENCE_CAP_REPLACEMENT and the new reference identifier. Evicted rows remain in formation history and are absent from the current projection. The fixed reference ignores subsequent complete hours. These are sampled calculation and cutoff comparisons, with browser display assessed separately. [CRT release and lifecycle rule](../../../docs/implementation/TF-I07-PLAN.md)

## Inventory labels

- IND-CANDLE-RANGE-THEORY is the family for the registered candle_range_theory indicator. The code chooses a supported H1/H4/D1 reference from M5/M15/H1 and independently configures source, selection, lifecycle and context.
- IND-CANDLE-RANGE-THEORY-FIXED-H1 selects exactly one H1 range from M5 with reference_start set. IND-CRT-A/B covered that fixed selection and first sweep, and this run provides an anchored control. [Original comparison](../README.md)
- IND-CANDLE-RANGE-THEORY-ROLLING leaves reference_start unset. max_ranges counts live zones, so terminal zones can free capacity before a later release. These cases isolate capacity from sweep-driven termination.
- IND-CANDLE-RANGE-THEORY-H4-D1 changes timeframe pairing while keeping aggregated evidence. The separate sample covered all three supported M15/H1 pairings. [Supplemental comparison](../supplement/README.md)
- IND-CANDLE-RANGE-THEORY-NATIVE changes source verification. It requires checksum-verifiable same-source native reference candles that agree with complete base-frame constituents. The archived positive case remains unavailable. [Supplemental comparison](../supplement/README.md)
- IND-CANDLE-RANGE-THEORY-CONTEXT groups context policy and invalidation settings for coverage. These settings can accompany either fixed or rolling selection. This run does not test their outcomes. [Catalog and modes](../../../research_backend/app/crt.py)

## Reproduction

~~~powershell
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/rolling/prepare.py
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/rolling/observe.py
~~~

The isolated chart server must be running on port 8367 for the second command.
