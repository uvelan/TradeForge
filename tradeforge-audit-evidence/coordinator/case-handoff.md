# Neutral case handoff

This is the coordinator's transcription of the settings, scopes and cutoffs delivered between the independent analyst and observer. The original submissions retain their own timestamps and seals. The purpose of the handoff was to identify the same occurrence without sharing the expected direction, prices, states or verdict.

The principal pair was Dukascopy saved EURUSD and GBPUSD M5 BID, feed `dukascopy-web-m1-v1`, 13 November 2026, 00:00–22:00 UTC. The M5 partition IDs were `ca01e9ac45346d7c9fdfdf4263085831a07735bc16158901c9a14187f77aaf4e` and `1cc6acc1b358b3b043438badc69f72413827a8cd5dad379de8e41dd9aaaecfd0`. Bar timestamps denote UTC opens. Initialize at 00:00 unless a case specifies other dates. [Provider and checksums](../analyst/provenance.json)

| Cases | Settings and observation times in UTC |
|---|---|
| IND-<catalog ID>-P<period> | Each of the 17 numerical IDs, default and P5, at 08:00/05/10, 12:00/05/10 and 15:00/05/10. Additional warm-up and first-output comparisons use the declared period. |
| IND-FVG-A/B/C | Inspect 08:00–08:10, 08:10–08:25 and 12:10–12:20 in five-minute steps. Compare wick and close mitigation. |
| IND-STRUCT-A/B | Left/right 3, zero pivot/break tolerance, strict ties, wick/close sources, wick candidates on/off and algorithms v1/v2. Inspect 08:45/50/55, 09:35/40/45/50 and 13:00–13:40 in five-minute steps. |
| IND-LIQ-A/B | Wick structure, equality 5 versus 1 bps, penetration/reclaim zero, minimum touches/spacing 2. Inspect 08:15/20/25, 08:45/50/55 and 12:50–13:15 in five-minute steps. |
| IND-OB-A | Structure v2, lookback and candidate age 20, zero minimum distances, wick/body geometry, wick/close mitigation, CHOCH disabled. Inspect 10:45/50/55 and 11:20/25/30/35. |
| IND-CRT-A/B | M5→H1 aggregated, fixed anchors 08:00 and 12:00. Inspect 08:55, 09:00/05/30/35/40 and 12:55, 13:00/05/10. |
| IND-SMT-A/B | EURUSD/GBPUSD. Symmetric period 3, exact-open alignment 0, tolerance 0.5 bps, confirmations 0 and 1. Inspect 09:00/05/10/15, 09:25/30/35/40, 12:50/55, 13:00 and 13:20/25/30. |
| IND-SESSION-A | Default Asia at 08:55/09:00/09:05, London at 16:55/17:00/17:05, New York at 21:55/22:00. |
| IND-LVL-D1/D2 | EURUSD M5 Nov 11–13 and Nov 17–18 across midnight. Check 23:55, 00:00, 00:05 and 00:10 with FX-weekly versus continuous calendar. |

The evaluator first received images only. The initial single-indicator context still contained a pinned price comparison. The corrected isolated FVG capture disabled that comparison before freezing. Independent recording, challenge and retest artifacts are linked from the [main report](../../TRADEFORGE_REPO_AUDIT.md).
