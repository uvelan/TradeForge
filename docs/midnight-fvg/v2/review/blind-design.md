# Independent expectations, before corrected ledgers

This first lock uses commit 124196df7b55e5d1f829cace0703d2de585671d2, the frozen v1 protocol and verdict, and the MetaQuotes-Demo archive. I am a separate Codex GPT-6 agent. The exact model variant is unavailable to me. The implementation agents and I share a workspace and model provider. I have not read corrected code, tests, ledgers or screenshots. Prior v1 results and the owner's expected controls were visible. These predictions test preservation and correctness, not novel trading performance.

| Case | Predicted observation |
|---|---|
| PAPER-REST | Two saved instructions on the same pair/session/workflow, second activation before first fill. Earlier instruction reserves slot. Later returns PAIR_BUSY, zero fills and zero realized R contribution. |
| PAPER-OPEN | Second activation after first fill but before exit. Same block. Submission order, retry, restart, rewind then advance leave the same result at a given cutoff. |
| PAPER-FREE | Earlier instruction terminal before later activation. Later enters its own timeline. A pass, unsaved mechanical instruction, instruction for another symbol, or decision beyond the cutoff contributes zero occupancy. Reads write zero records. |
| MANUAL | If mechanical limit crosses and saved manual limit never crosses on its executable side, journal replay displays the three saved prices with no fill and no realized R. A saved manual limit that crosses executes at that declared price, beginning after decision +1 ms, with its own markers. A pass has no operator fill. |
| FIXTURE-CLEAR | Published complete USD and countercurrency schedules covering the full inclusive exclusion interval, no high impact event: PASS. |
| FIXTURE-BLACKOUT | High impact release at exactly either endpoint of the 30-minute exclusion: NEWS_BLACKOUT. Pending instruction cancels on entry to blackout before any simultaneous fill. |
| FIXTURE-UNKNOWN | One currency absent, or missing coverage anywhere in the window: UNKNOWN_CALENDAR when no known event establishes blackout. |
| FIXTURE-REVISION | Original schedule governs until revision publication; revision or cancellation applies only from publication onward. Rewind restores earlier version. |
| JUNE12-GBP-SHORT / AUD-SHORT / AUD-LONG | No baseline order in any supplied direction; AUD long closing break failed volume. Control strict calendar unknown. Separate GBP long is distinct. These expectations were already public in v1. |
| AUDUSD-766437cb803737321849 | Independently read partition ordinal 9285: 1764748846383, bid 65787 ask 65791. Short entry 65787. Ordinal 11868: 1764756005092, bid 65814 ask 65818. Session-end cover is 5.092 seconds late and gives (65787-65818)/75 = -0.413333R under the published engine. Strict five-second interpretation leaves exit unresolved. Development only. |

Historical source-specific predictions and operator case identifiers require the selected input windows. No historical clear or blackout is claimed from fixtures.
