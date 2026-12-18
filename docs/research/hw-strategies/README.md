# TradeForge integration plan for MyTreade and HW-4 through HW-25

**Strategy Lab → Three-Candle CRT → [EURUSD forward](eurusd-forward.md)** registers the daily-sweep, session-SMT and intrabar level-retest configuration for prospective paper scoring on MetaQuotes Demo and Exness Standard.

**Strategy Lab → Three-Candle CRT → NY reversal** compares [intrabar breaks and M5 closes](ny-reversal.md) alongside the [original session rules](phase7.md). Adjust the sweep, timing, SMT reference, retest price and costs in this workspace. The phase numbers below identify historical studies.

**Phases 1–6 are available in Forex → Strategy Lab → Three-Candle CRT.** Compare the [original level retest](three-candle-backtest.md), [four zone entries after MSS or CISD](phase2-backtest.md), [prior SMT and third timeframes](phase3-backtest.md), and [sessions, ranges and the combined backtest](all-phases.md). Phase 6 links chart examples to optional journal notes. The [five-year Phase 2 and Phase 3 study](phase23-costs.md) uses verified execution ticks for EURUSD, NZDUSD, GBPUSD and AUDUSD on both feeds. The existing chart detector remains separate and may confirm hours earlier. The design notes below describe the original proposal and the wider roadmap.

[Written rules and comparison with every PDF](mytreade.md) · [Chart index](chart-index.csv) · [Validated M1 component draft](eurusd-m1-retest.draft.json) · [Existing Midnight comparison](../../midnight-fvg/reference-v6.md)

## What the Word notes change

| Decision | Consequence for the app |
|---|---|
| Separate ordinary sweeps from three-candle CRT | Require two adjacent, completed higher-frame candles for the written model. Store the key level that candle one touched. Evaluate the lower-frame retest only after candle two closes inside. |
| Validate entry zones before selecting them | A fresh OB needs an associated FVG and BOS or MSS. Reject previously used blocks in this model. A failed gap can become an inversion FVG. A failed OB can become a breaker. Each needs a later retest of its own original zone. |
| Put SMT before the shift | Verify that the divergence was knowable before the MSS or CISD. Keep an SMT-free CRT baseline. Never infer timing from the order of screenshots. |
| Resolve Silver Bullet hours and split the rules | The notes identify 03:00–04:00, 10:00–11:00 and 14:00–15:00 New York. Keep the written any-sweep checklist separate from the H1-high illustration with its 1:3 ratio. |
| Keep unquantified ideas visible | Add review labels for mitigation blocks, BPR, timed CRT (1-5-9), Forever and market phases. The notes do not specify enough to generate independent orders for these. |

## Scope and reading key

I reviewed 209 image-only pages across HW-4 through HW-25. Comparing rendered pages at 1,600 pixels wide found 201 distinct images. HW-8 duplicates all eight HW-7 pages visually. The index covers every page once, grouping adjacent charts by topic into 93 rows, 89 after excluding HW-8. Multiple views can show the same market event. These counts measure coverage, not independent trades.

The **15 chart families** and **22 Word references** are overlapping groupings of setups, filters, settings and incomplete notes. In the index, `related_word_rules` points to W01–W22 in the [source review](mytreade.md). Side means the marked bias or direction inferred from the drawing. A map has no entry, and a conflict needs review. Timeframes run from context to detail even when the PDF presents the pages in a different order. No universal position size, expiry or win rate is established.

BSL and SSL mark buy-side liquidity above highs and sell-side liquidity below lows. MSS means market structure shift, CISD means change in state of delivery, FVG means fair value gap and OB means order block. SMT compares swings in two instruments. CRT means candle range theory. D1, H4 and M15 mean daily, four-hour and fifteen-minute bars. Each page reference below uses the PDF page number, starting at 1.

## Strategy and annotation inventory

The middle column describes the charts. The right column proposes engineering work. Treat each alternative entry style as a separate variant until the selection rule is known.

| Family and source pages | What the charts show | How to integrate |
|---|---|---|
| **A · Swing liquidity and zone reactions**. HW-4 pp. 1–16, HW-5 pp. 1–8, HW-13 pp. 1–12, HW-18 pp. 9–10 | Mark highs/lows or a larger OB/FVG. On D1 → H1, H4 → M15 or H1 → M5, look for a shift and a local gap, an OB, a breaker or a CISD entry. HW-4 pp. 1–8 only map levels. | Reuse structure, FVG and OB calculations. Distinguish single pivots from repeated-touch liquidity pools. Store the swept side, the zone direction and the exact zone revisited. |
| **B · SMR reversal**. HW-6 pp. 1–4 | H4 SSL taken, a multi-swing low marked SMR, then M15 MSS. NZDUSD uses an OB, GBPUSD a breaker. Both are buys. | Keep the SMR shape as a review tag until swing count, depth and confirmation are specified. A sell mirror would be a new hypothesis. |
| **C · Candle sweep and reclaim**. HW-7/8 pp. 1–8, HW-9 pp. 1–8, HW-14 pp. 7–8 | Candle 1 supplies the boundary. Candle 2 trades beyond it and its close is marked. A third-candle entry is explicit in HW-7 p. 5. Variants use D1 → H1/M15, H4 → M15 with FVG context, or London M15 → M1 CISD/OB. | Add the adjacent higher-frame rule in W11. Existing chart CRT needs a reclaim on the breaching lower-frame bar. Its candidate age limits pending observations. It does not wait for candle two's higher-frame close. |
| **D · SMT divergence**. HW-10, HW-11, HW-18 pp. 3–8 and 11–16, HW-24 pp. 1–12 | Compare highs or lows around liquidity, an OB or a gap. Confirm with MSS or CISD and use an FVG, breaker or CISD. HW-10 shows H4 and M15 EURUSD/GBPUSD. HW-11 shows EURUSD/GBPCAD and AUDUSD/NZDUSD in the expanded comparison panes. HW-24 p. 3 calls a short “FOREVER with SMT”. | Bind both confirmed pivot sequences and the traded leg. Require usable history from both feeds. Store unidentified peers as unknown. Treat the additional name as a label until distinct rules are supplied. |
| **E · Nested zones**. HW-12 pp. 1–13, HW-18 pp. 1–2 | D1 FVG → H1 CISD or MSS with FVG/OB → M5 breaker or FVG. H4 FVG → M15 sweep/MSS/OB → M3 breaker or OB. A shorter D1 → H1 variant also appears. | Support three distinct timeframes and link each child setup to its parent zone. Decide whether a touch, overlap or full containment qualifies. |
| **F · Session ranges and Power of Three (PO3)**. HW-14 pp. 1–6 | Asia, London and New York ranges. A London M15 buy uses M1 MSS/FVG. A NY AM M15 sell uses M1 MSS/OB. | Publish versioned session opens and completed range highs/lows. Define measurable conditions for accumulation, manipulation and distribution before enabling PO3 signals. |
| **G · Silver Bullet**. HW-15 pp. 1–4 | M1 high sweep → MSS/FVG shorts at 10–11. Low sweep → CISD/breaker buy at 03–04 and MSS/FVG buy in the afternoon. The screenshots display UTC−5. | Use W14's New York windows. Record which event falls within each window and compare entry-only versus full-sequence timing. |
| **H · Asia sweep / Turtle Soup**. HW-16 pp. 1–11 | Take the Asian high or low in London or NY AM. Some examples show H1 OB/FVG confirmation. Gold uses an M3 breaker or M1 FVG on the same London low. EURUSD uses M3 FVG shorts. | Freeze the Asian range before the next session. Track breach, return and confirmation separately. Group the gold views by sweep so two triggers cannot double-count one opportunity. |
| **I · IPDA old extremes**. HW-17 pp. 1–12 | Daily 60-day low/high, 20-day low and 40-day high sweeps. H1 CISD or FVG confirmation, then M5 CISD/MSS and FVG. | Build 20/40/60 completed-day references. Resolve calendar days versus trading days and old pivot versus rolling extreme. Require full history and exclude the forming day. |
| **J · Premium/discount and 0.62**. HW-18 midpoint drawings, HW-19 pp. 1–6 | Range midpoint plus FVG/MSS. HW-19 names 0.62 entries with CISD or MSS on M15 or M5. The drawings also show 0.5, 0.705 and 0.79. | Freeze the measured leg and its direction before a retracement. For an up leg test high minus 0.62 × range, for a down leg low plus 0.62 × range. Confirm anchors and tolerance. Do not turn every plotted line into an entry. |
| **K · 1 AM sweep**. HW-20 pp. 1–11 | H4 high/low reference, sometimes a larger gap, M15 confirmation or “no confirm”, then M3 MSS/FVG. | Define the reference candle's start, duration and timezone. Test mandatory M15 confirmation separately from an M3-only branch. Quarantine the contradictory direction on pp. 1–3. |
| **L · Previous range and market phases**. HW-21 pp. 1–8 | Previous day or H4 sweep with close inside. H1 or M15 annotations mark reversal, expansion, retracement, consolidation and gaps. | Use the close-inside event for bias. Keep phases as replay/journal tags until thresholds and transition rules exist. |
| **M · External/internal range liquidity (ERL/IRL)**. HW-22 pp. 1–4, HW-23 pp. 1–4 | Horizontal external swings and internal zones alternate across MNQ, GBPUSD, AUDUSD and gold on D1/H4/H1. | Show source swings and internal zones as chart context. Test a target rule only after specifying the active range, eligible zone types, direction and when a level is consumed. |
| **N · LRB/LRS and ACC stages**. HW-23 pp. 5–12, HW-24 pp. 13–15 | H4 ERL/IRL → M15 low-risk buy/sell labels, ACC1, retracement (RET) and ACC2. BTCUSDT shows LRS, ACC1 and SMT. | Store each stage as a timestamped annotation. The “low risk” label has no measured risk attached. Require explicit phase boundaries, invalidation and a peer for BTC before automation. |
| **O · Midnight FVG**. HW-25 pp. 1–3 | London charts with a midnight line, M15 gap and M3 entries. Two sells revisit the upper zone. The AUDUSD buy reverses below it. | Reuse TradeForge's June 12 studies and V6 reference replay. Keep these examples out of independent testing. See the reconciliation below. |

### How to represent the entry choices

Give each example separate fields for the reference level, confirmation and entry. For instance, HW-5 p. 6 uses CISD as the entry itself, while HW-14 p. 8 pairs CISD confirmation with an OB entry. Combining both into one mandatory sequence would lose that distinction.

| Entry type | Proposed research rule | Choice the drawings leave open |
|---|---|---|
| FVG | After a confirmed three-bar gap, track the first subsequent return to its price interval. | Near edge, midpoint or close inside. A wick touch and a fill are separate events. |
| OB | Require an unused opposing candle, linked FVG and BOS or displaced MSS. Track the first return. | Body versus wick limits, when a touch consumes a block, and the unfinished liquidity criterion in W04. |
| Inversion FVG | Link the original gap to its directional failure and a later retest as opposite support or resistance. | Wick versus close failure and how a retest establishes acceptance. |
| Mitigation block | Allow a manual low-to-failed-low annotation tied to a pullback candle after a failed MSS. | Insufficient rules for automatic detection or a mirrored high-side version. |
| Breaker | Record an existing block being broken, then a retest from the opposite side. The failed block and its retest must share an ID. | Which block qualifies, what counts as failure and whether another MSS is required. |
| CISD | For a buy, require a close above the opening price of the first candle in the preceding bearish run. Reverse for a sell. | Handling dojis and whether to act after the close or await a separate zone retest. |
| 0.62 | Bind the retracement to a confirmed leg using the calculation in J. | Whether the retracement itself is the entry or requires a fresh FVG, MSS or CISD. |

### Source decisions that affect code

- **HW-9 pp. 5–6** show JPY/EUR, not the usual EUR/JPY orientation. Preserve the quoted instrument. HW-18 p. 9 says XAUUSD D1 in text but its header shows AUDUSD H4 and p. 10 shows AUDUSD M15. The index records the header and flags the conflict.
- **HW-15 p. 3** says 2–4 PM but the guides and both Word sources agree on 14:00–15:00 New York. HW-20 p. 1 mixes “1H” and “1 AM”. W17 leaves that clock unspecified. Do not copy Silver Bullet's timezone to other models without evidence.
- **HW-20 pp. 1–3** start with a buy label and end with a short box. **HW-21 p. 5** calls a high sweep a buy. Keep the original labels and require review before assigning an automated side. Where an SMT comparison pane lacks a symbol, price scale alone cannot identify it.

## What already works for Midnight

In Forex → Market Terminal, open **June 12 annotated charts** for the drawings or **Midnight FVG playbook** for historical replay. With the verified archives installed, choose **Midnight v6 · M15 retest and M3 reversal**. The [study data](../../../frontend/src/midnightStudies.ts) match all nine printed prices below. Gross planned R is the absolute target distance divided by the absolute stop distance.

| HW-25 page and June 12, 2026 drawing | Entry | Stop | Target | Planned R | Existing V6 audit across three feeds |
|---|---:|---:|---:|---:|---|
| 1 · GBPUSD short | 1.34059 | 1.34108 | 1.33961 | 2.000 | News exclusion |
| 2 · AUDUSD long | 0.70252 | 0.70212 | 0.70355 | 2.575 | Two volume rejections. One accepted limit cancelled on stale quotes |
| 3 · AUDUSD short | 0.70360 | 0.70400 | 0.70280 | 2.000 | Volume and displacement checks failed |

The [existing V6 study](../../midnight-fvg/reference-v6.md) reports nine pattern matches, one qualified plan and **zero fills** for those examples. It used MetaQuotes, Exness and Dukascopy. The source drawings use FP Markets and OANDA. V6's 02:00–05:00 New York scan, H1 bias, near-edge limit, buffered stop, structural target capped at 2R and execution checks are app policies. In particular the AUDUSD long drawing exceeds that cap. The older [strict replay](../../midnight-fvg/v2/june-12-originals/README.md) uses different tests. These results come from repository records. No new backtest was run.

## Where to integrate in TradeForge

Reviewed at Git revision `29635bc`. The chart, replay, generic saved strategy and Midnight paths have different capabilities.

| Existing code | Useful today | Boundary to address |
|---|---|---|
| [Strategy Builder](../../../frontend/src/StrategyBuilder.tsx), [templates](../../../research_backend/app/strategy_routes.py), [catalog](../../../research_backend/app/strategy_catalog.py) | Schema 2 has bullish/bearish CRT with SMT drafts and M1 gap retest examples. Six indicator families cover CRT, SMT, structure, liquidity, gaps and blocks. | Generic bindings allow EURUSD/GBPUSD and M1/M5. CRT uses H1 aggregated from M5. The positive pair must use compatible source and price basis. A fixed long/short intent does not filter gap direction. |
| [Chart CRT](../../../research_backend/app/crt.py), [coverage](../../../research_backend/app/indicator_coverage.py), [liquidity](../../../research_backend/app/liquidity.py) | Chart CRT also supports H4/D1 references on M15 and D1 on H1. Closed-window checks and previous levels already exist. | Chart overlays alone cannot satisfy a saved condition. Pools require at least two touches. A single old high or low needs its own evidence. |
| [Replay MSS](../../../research_backend/app/replay_structure.py), [London CISD](../../../research_backend/app/london_setup.py), [Midnight structure](../../../research_backend/app/midnight_reference.py) | Replay MSS requires a confirmed change of character (CHOCH) plus a directional body of at least 0.00100 price units. London CISD checks the first open in an opposing candle run. V6 tests the last opposite candle's wick. | Keep these definitions distinct. London CISD also requires its London 10:00–10:15 window, EURUSD M1 and paired M15 SMT. None is a general saved MSS/CISD rule. Breakers need their own failed-block and retest lifecycle. |
| [Definitions](../../../research_backend/app/strategy_definitions.py), [binding](../../../research_backend/app/strategy_binding.py), [evaluator](../../../research_backend/app/strategy_evaluator.py) | Context, setup, trigger, invalidation, sequence, expiry and same-family binding can preserve a specific zone through a retest. | Generic gap and OB observations expose state. Sweep state alone does not encode which side was taken. Dynamic zone prices, swing stops and liquidity targets need support beyond fixed entry prices, fixed-pip stops and reward multiples. |
| [Midnight replay](../../../research_backend/app/midnight_routes.py), [saved Midnight](../../../research_backend/app/strategy_midnight.py), [rules](../../../research_backend/app/midnight_rules.json) | Dedicated GBPUSD/AUDUSD research uses M3/M15/H1. Replay also supports normalized, reference and adaptive workflows. | Frozen schema 3 accepts strict, baseline, sequential, external and context. The V6 reference and adaptive workflows are separate from saved templates. Preserve existing input hashes and rules. |
| [Recording automation](../../STRATEGY_AUTOMATION.md), [session UI](../../../frontend/src/SessionIntelligence.tsx) | Recording scans can evaluate eligible schema 2 MT5 BID strategies. The UI can highlight sessions. | Session graphics do not supply a saved session condition. Recording automation cannot run Midnight or arbitrary higher frames. Keep new work in historical research until separately supported. |

### A working schema check

The [JSON draft](eurusd-m1-retest.draft.json) demonstrates the expressible part of HW-15 p. 1. It requires bearish CHOCH, a later active M1 gap and then partial close mitigation of **that same gap**. Full mitigation of that gap is the illustrative invalidation. CHOCH is a proxy for MSS. Gap direction, the high sweep and the 10–11 session remain unverified. A one-hour evidence age does not enforce a time of day. The 32-candidate limit and mitigation choices are engineering examples.

I called `validate_definition` locally. The draft passed with 15 unresolved fields for expiry, risk, costs, execution and management. Marking it ready failed. Separate mutations using USDJPY, H4 context, M15 trigger, MSS, session membership and an unrelated retest alias all failed. The five saved Midnight variants passed. Schema 3 rejected `reference` and `adaptive`. This checks the contract only. It does not save a strategy or evaluate prices.

To repeat the read-only validation from the repository root with the local API running, use PowerShell.

```powershell
$body = Get-Content -Raw -LiteralPath 'docs/research/hw-strategies/eurusd-m1-retest.draft.json'
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/research/api/strategies/v1/validate' -ContentType 'application/json' -Body $body
```

## First new study and acceptance tests

### 1. Compare two CRT clocks

The [current detector](../../../research_backend/app/crt.py) forms a higher-frame reference and checks each lower-frame bar against that reference. I exercised `evaluate_crt` directly on synthetic M15 bars with a continuous schedule. Sixteen bars from 08:00 to 12:00 UTC formed an H4 range of 100–105. The next H4 ends at 16:00. The table reports the existing sweep event and the proposed W11 range condition only. A complete setup still needs a key-level tap and confirmation.

| Synthetic path | Existing chart sweep event | Proposed W11 range condition |
|---|---|---|
| First M15 low 99, close 101. Only that child is available | Low reclaimed at 12:15 | Pending until 16:00 |
| Same start, last M15 closes 99.5 | Earlier 12:15 reclaim exists | Reject outside close |
| First M15 low 99, close 99.5. Next recovers to 101. H4 closes 103 | Candidate only for that reference | Low reclaimed at 16:00 |
| One child trades 99–106 | Ambiguous | Reject both-side sweep as a research policy |
| Child only touches 100 | No sweep | Require actual penetration |
| Child trades 99 and closes at 100 | Candidate only | If the H4 ends at 100, reject under strict-inside policy |

Preserve the existing behavior for previous versions. A different time of confirmation can change every later signal. These are synthetic checks of the current indicator. The proposed column is an acceptance specification.

### 2. Build the written model in replay

1. **Reference.** Record a support or resistance zone known before the first candle taps it. Start with a preselected, timestamped zone for manual replay. For automated studies, pin an eligible OB or FVG and its creation time. Do not choose the zone after observing the reversal.
2. **Range.** Freeze candle one. Wait for the immediately following complete higher-frame candle. For a long require low₂ < low₁ and low₁ < close₂ < high₁. For a short require high₂ > high₁ with the same inside close. Exclude both-side sweeps, ties and incomplete aggregates in the first version. Use the latest actual input availability time if later than the scheduled close.
3. **Confirmation and trigger.** On the lower frame, start with a displaced break against the prior trend and a later retest of the identified MSS zone. Record the swing ID and confirmation time. Select and version a zone definition before testing, for example the first same-direction FVG formed on the shift. Test CISD as a separate alternative. In the SMT variant, both legs must confirm before MSS or CISD. Never use a peer pivot whose confirmation arrives later.
4. **Outcome.** Model the stop beyond candle two's extreme and compare the opposite boundary of candle one against a separately defined next-liquidity target. Reject a stale target already consumed before entry. An expiry at the end of candle three and a one-tick stop buffer are proposed experiments. Neither is specified by the notes. Keep intraday cutoff, costs, spread and fill assumptions explicit. Separate signal detection from simulated execution.
5. **Comparison.** Use HW-7 and HW-9 to review the written candle sequence. Start the engineering test on EURUSD with H4 → M15 bars. Keep HW-13 pp. 9–12 as an independent single-sweep → MSS → FVG comparison without mandatory candle-one tap or candle-two inside close. Do not count the same market event twice. Require verified data before matching any chart by date.

### 3. Extend the shared components

| Priority | Work and existing code | Acceptance check |
|---|---|---|
| 1 · Timeframes and evidence | Extend [source selection](../../../research_backend/app/strategy_evaluation_sources.py), [evidence publication](../../../research_backend/app/strategy_evidence.py), the catalog, definitions, evaluator and [frontend types](../../../frontend/src/strategyTypes.ts) together. Add a separate version for the W11 rule. Start with H4 → M15 and D1 → H1. Keep W1 → H4 and nested M3 paths explicit. | No signal before both higher candles are complete. Missing children, unknown schedules or late data produce an unavailable result. Older saved definitions replay unchanged. |
| 2 · Direction, freshness and retests | Reuse [structure](../../../research_backend/app/market_structure.py), [OB](../../../research_backend/app/order_blocks.py) and [FVG](../../../research_backend/app/fvg.py). Publish direction, formation, first touch, failure reason and source IDs. Derive IFVG and breaker events from linked failures, preserving the original object. | Wick-only BOS fails. Prior use excludes an OB. A fully mitigated zone or missing interval cannot substitute for a confirmed break. No same-bar flip and retest. An unrelated gap cannot satisfy the setup. |
| 3 · Confirmation order | Isolate CISD's opposing-run calculation from the London filter. Add a versioned displacement test for MSS. The current CRT/SMT starter orders reclaim before divergence, but has no subsequent MSS/CISD rule. Add that relationship only to the combined variant. | Compare no SMT, valid prior SMT, late SMT, missing peer and same-time ties. Only the prior confirmed case passes a strict SMT-before-shift rule. |
| 4 · Sessions | Add named model clocks to the backend and [session UI](../../../frontend/src/marketSessions.ts). Its current same-day helper rejects 20:00–00:00. Use an explicit next-day end for Asia. Keep W13 separate from the New York Silver Bullet windows. | Check daylight-saving transitions and both window endpoints. Test an entry just inside with a sweep just before. No automatic 3R assumption for no-bias entries. |
| 5 · Range tools | Add presets to [drawing geometry](../../../frontend/src/drawingGeometry.ts) and [drawing controls](../../../frontend/src/Drawings.tsx). Today the drawing uses 0.618 and 0.786. W16 explicitly uses 0.62 and 0.79, plus 0.705. Pin the two anchors and preset with each drawing. Add complete 20/40/60-day history for W15. | Test both anchor directions, exact ratios and unchanged historical drawings. The negative extension levels must never create targets by default. |
| 6 · Review and additional markets | Link the chart index to journal examples. Keep W09, W10, W17–W20 and W22 available for review where rules are incomplete. Require feed, price increment, session and coverage checks before adding instruments. MNQ needs contract and rollover rules. BTCUSDT needs verified history beyond the [chart feed](../../../README.md). | Never infer an unnamed peer, a missing trade side or a contract from its price. A tag alone cannot create a signal. |

**Release checks.** Repeat each detector on prefixes of the same data and verify that later bars never alter earlier decisions. Test long and short cases, ambiguous intrabar paths and stale quotes. Group duplicate views and feeds for the same event together and keep development examples outside the holdout. Report detections, eligible plans, submitted limits, fills, cancellations and exits separately. Measure returns only from simulated fills with explicit costs.

All studies use historical replay. Saving a chart note is an explicit journal action. No monitor, risk setting or order is created.
