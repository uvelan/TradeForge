# Supplemental genuine indicator comparisons

The supplemental suite returned 59 matched results and six indeterminate native CRT results. The [sealed expectations and requests](sealed-expectations.json) were hashed [before HTTP observation](seal.txt). The [HTTP receipt](observed.jsonl.gz) and [case results](results.json) retain every evaluated cutoff. The suite uses checksum-verified Dukascopy BID candle inputs, independent arithmetic, and the isolated chart server on port 8367. For source IDs, gaps and prices, see [provenance](../../analyst/provenance.json).

| Mode | Outcome | Tested scope |
| --- | --- | --- |
| Structure ties | 12 matched | Strict and earliest at the same six UTC cutoffs. Tested around the 01:00 high and 14:15 low confirmation on Nov 13, at M5, left/right 3 and zero tolerance. |
| FVG thresholds | 7 matched | At Nov 13 12:20 UTC, the 08:00–12:20 sample contains 12 baseline formations. Min price 0.00013, min 1.1 bps and 13 declared ticks of 0.00001 each leave five. Thirteen ticks with missing metadata leaves zero. Wilder ATR multiplier 0.45 leaves four and their ATR values match. Directional middle-body displacement with a 1.0 bps minimum leaves 11. |
| Order block CHOCH and thresholds | 12 matched | EURUSD M5 on Nov 13 at 04:15 bearish CHOCH, 06:40 bullish CHOCH and 10:50 bearish BOS. Baselines compare enabled and disabled CHOCH. A minimum break distance just beyond each genuine break and a minimum break-body displacement just beyond each observed displacement filter the target formation. |
| CRT aggregated H4 and D1 | 9 matched | M15→H4 on Nov 13 and M15→D1 / H1→D1 at the Nov 17 to 18 UTC boundary. Each request carries directly derived complete base-frame candles. The base-frame candle is built only if every M5 child is present. Verify absence before completion, correct OHLC and midpoint at release, and presence one base candle later. |
| CRT native H4 and D1 | 6 prerequisite checks matched, 6 calculations indeterminate | Without extended same-source history, requests return 422 and state the requirement. With extended history configured, requests return HISTORY_UNAVAILABLE and no formation. Archive lookup cannot resolve an M15/H1 base series. The local market catalog used for this audit also lacks an immutable H4/D1 reference. |
| SMT legacy | 13 matched | Exact same UTC opens, 0.5 bps, symmetric period 3, confirmations zero and one at six cutoffs, plus empty peer. Pivots, leaders and transition times match the nominal oracle. The earlier strict simulation compared the same rule settings at overlapping cutoffs. This legacy input path uses caller-supplied candle bars and replay mode. |

Run from the checkout root. The isolated server must be running for the second command. The preparation script requires PyArrow from the repository virtual environment. The HTTP capture uses its HTTPX package.

~~~powershell
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/supplement/prepare.py
.venv/Scripts/python.exe -B tradeforge-audit-evidence/comparison/supplement/observe_and_compare.py
~~~

The first supplemental run used a shared mutable request dictionary when adding the missing-peer control. That emptied the peer input for the 13:30 one-confirmation comparison and produced a false discrepancy. The first [sealed inputs](first-run/sealed-expectations.json), [HTTP receipt](first-run/observed.jsonl.gz), and [comparison](first-run/results.json) remain available. The corrected run gives the empty-peer control its own request dictionary and verifies the 13:30 paired result. Native CRT checks initially expected an empty 200 response for missing history; the second run distinguishes the documented 422 prerequisite guard from an extended request whose calculation lacks underlying data.

This supplement exercises calculation responses. Native reference calculations, strict recorded-arrival timing, positive prior-week availability, chart rendering for these added modes, configurable overnight/DST sessions, and nonzero SMT matching windows remain outside the verified scope.
