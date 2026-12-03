# Matched event comparisons

Compared the sealed [raw-price expectations](../analyst/README.md) and [HTTP responses](../chart/engine-observations.jsonl.gz) after both submissions were recorded. Run from the checkout root.

~~~powershell
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/compare_events.py
~~~

The comparator reads both artifacts and writes [assertions by case and cutoff](matched-cases.jsonl) and [counts](counts.json). Each assertion is one scope/cutoff/property comparison, with lists compared as sets of market coordinates, state and geometry. These counts describe repeated API checks across cutoffs and settings. Where an event collection declares a truncated page, a returned subset cannot establish that an omitted expected event is absent. Price fields are rounded to eight decimals before comparison. No browser geometry or visual readability claim follows from an API match.

| Family | Matched | Indeterminate | Verified scope |
| --- | ---: | ---: | --- |
| Structure | 256 | 0 | Pivot origin, release, side, price and classification. Break kind, level, origin and release. Wick/close input, version 1/2, wick candidate toggles on the continuous grid. The separate earliest-tie oracle variant did not have a matching captured response. |
| Liquidity | 48 | 0 | Both pool widths, confirmed members, direction, candidate/break/sweep transitions at 1 bps and 5 bps equality. |
| FVG | 194 | 0 | Up and down formations, exact-boundary equality near miss, source OHLC, close availability and revisions at the selected cutoffs under wick and close mitigation. |
| Order block | 56 | 0 | 10:50 UTC bearish BOS, origin bar, source OHLC, zone boundaries, release and subsequent mitigation states. Wick/body geometry and wick/close mitigation. |
| CRT | 20 | 0 | Fixed 08:00 and 12:00 UTC H1 reference ranges, constituent count, midpoint, release and first sweep on M5 using aggregated candles. |
| Asia, London and New York sessions | 16 | 0 | Every rolling high/low point returned at tested cutoffs, including confirmation at each session end. |
| Prior day | 129 | 0 | Incomplete Nov 12 and complete Nov 17 UTC days, line eligibility, extrema and counts, under continuous, FX-weekly and unknown schedule settings where applicable. |
| Prior week | 72 | 0 | Refusal to publish confirmed levels given the supplied coverage across schedule modes. Positive complete-week availability is unverified. |
| SMT | 28 | 28 | Exact UTC-open pairs, all four pivot prices, direction, leader and candidate/confirmation/invalidation at zero modeled delay, confirmation counts zero and one. Strict recorded replies were PARTIAL / UNVERIFIED_AVAILABILITY with zero events because the archive supplies no genuine recorded arrival timestamps. Event expiry is outside the legacy oracle's scope. |
| **Total** | **819** | **28** | |

## Reconciled differences

The first comparison preserved 13 raw assertion differences in [raw output](raw-differences.jsonl) and [raw counts](raw-counts.json). The original expectations and HTTP responses retain their checksums. The comparator makes two explicit lifecycle interpretations.

- Liquidity had 12 repeated differences for the 5 bps configuration. Its price levels, touch membership, event timing and actual sweep events agreed; the independent oracle labeled new membership revisions ACTIVE even while an earlier sweep candidate remained unresolved. In the product, adding a confirmed pivot preserves the pool's candidate state. The original rules allow a later candle to resolve the candidate only through its own qualifying crossing. At 08:15 UTC, for example, the affected BSL range at 1.10610–1.10636 already had a sweep candidate and its later membership updates preserved that status. The comparator carries candidate state forward through membership revisions. [Pool rules](../../docs/implementation/TF-I04-PLAN.md) · [Pool transition source](../../research_backend/app/liquidity.py)
- Order blocks had one difference for wick geometry and close mitigation. The 10:50 UTC bearish block spans 1.10528–1.10547. The 11:25 candle's 1.10544 close recorded 84.21052632% partial penetration at the 11:30 cutoff. The next candle's 1.10534 close was shallower and left the same state and depth at the 11:35 cutoff. The original oracle proposed a redundant revision with identical state and depth. The product's monotone penetration rule publishes progress beyond the recorded depth after the first touch, so the comparator collapses successive identical state/depth entries. The wick-mitigation branch does record the 11:30 candle's high of 1.10547 as a full fill at 11:35. [Block rules](../../docs/implementation/TF-I06-PLAN.md) · [Depth and revision source](../../research_backend/app/order_blocks.py)

No remaining disagreement was found in the matched scope. See the independent submission for unevaluated settings and data gaps.
