# Selected held-out decisions

NY and IST times identify the decision when a plan exists and the arm close otherwise. The blind algorithm independently reconstructed both branches from the archived quotes. Strict result documents the first blocker. The [paired case records](paired-workflow-cases.json) include the raw expected fill and exit, actual lifecycle, levels, gate values and application replay locators.

| Pair / branch | NY | IST | Baseline expected | Baseline actual | Comparison | Strict |
|---|---|---|---|---|---|---|
| AUDUSD short | 2026-09-01 04:06 | 2026-09-01 13:36 | rejected_gap | NO_BOUND_3M_GAP | pass | Calendar unavailable |
| AUDUSD long | 2026-09-15 03:03 | 2026-09-15 12:33 | rejected_volume | VOLUME_NOT_ABOVE_MEDIAN | pass | Calendar unavailable |
| AUDUSD long | 2026-09-22 04:54 | 2026-09-22 14:24 | time | TIME_EXIT | pass | Calendar unavailable |
| AUDUSD short | 2026-10-15 02:30 | 2026-10-15 12:00 | target | TARGET | pass | Calendar unavailable |
| AUDUSD long | 2026-11-09 03:27 | 2026-11-09 13:57 | expired_unfilled | SESSION_END | pass | Calendar unavailable |
| AUDUSD short | 2026-11-30 03:27 | 2026-11-30 13:57 | expired_unfilled | SESSION_END | pass | Calendar unavailable |
| GBPUSD long | 2026-08-31 04:06 | 2026-08-31 13:36 | time | TIME_EXIT | pass | Calendar unavailable |
| GBPUSD long | 2026-09-01 04:12 | 2026-09-01 13:42 | rejected_volume | VOLUME_NOT_ABOVE_MEDIAN | fail (15m_context) | Calendar unavailable |
| GBPUSD short | 2026-09-01 03:48 | 2026-09-01 13:18 | rejected_gap | NO_BOUND_3M_GAP | pass | Calendar unavailable |
| GBPUSD short | 2026-09-08 03:27 | 2026-09-08 12:57 | time | TIME_EXIT | pass | Calendar unavailable |
| GBPUSD long | 2026-10-19 04:42 | 2026-10-19 14:12 | expired_unfilled | SESSION_END | fail (15m_context) | Calendar unavailable |
