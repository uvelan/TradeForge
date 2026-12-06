# June 3 raw quote lock

The parent identified the reviewer model selection as GPT-6.2-astra. I used no implementation imports. Raw GBPUSD-2026-06-03.parquet SHA-256 is 815f63edff9c175585305d4beaa398762b19500f9ad326633f4c3a4a6542b8fe. Prices below are integer points, times epoch milliseconds and row numbers zero-based physical ordinals. I scanned forward for the first ask at/below a long entry or bid at/above a short entry, then inspected the opposite executable side for exits.

Earlier long 4697798064b568e4d124 activates at 1780472340001. Later short 03af6cf2ba0ebe52881d activates at 1780476120001.

| Earlier saved entry / stop / target | Prediction at later activation | Raw evidence |
|---|---|---|
| 134403 / 134350 / 134442 | Earlier resting, later PAIR_BUSY. Earlier stays unfilled through 05:00 NY. | First ask <=134403 occurs after session, row 39221 at 1780489817872. |
| 134414 / 134350 / 134540 | Earlier open, later PAIR_BUSY. | Fill row 24028 at 1780476031195, bid/ask 134408/134414. No stop or target before later activation. |
| 134540 / 134450 / 134580 | Earlier target before later activation. Later can fill. | Earlier fill row 19557 at 1780472411727, 134534/134540. Target row 19751 at 1780472600394, 134581/134587. Book +40/90 R. |
| No earlier reservation | Later 134450 / 134540 / 134435 fills and exits target. | Fill row 24564 at 1780476418727, 134453/134459. Exit row 24873 at 1780476708376, 134423/134429. Conservative short entry 134450, target 134435, +15/90 R. |

These are pre-reveal expectations. Reversed submission must give identical final results once both instructions are known.
