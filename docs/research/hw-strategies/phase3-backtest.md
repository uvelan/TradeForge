# Phase 3 · SMT confirmation and multi-timeframe CRT

**The extra filters produced too few paired trades to establish a consistent improvement.** On MetaQuotes, 19 of 194 first shifts passed SMT, representing 15 distinct divergence IDs. The M3/M5 confirmation then passed 15 of those 19. Only 10 level trades and nine gap trades closed with both conditions. Multiple models can trade the same move.

[Main summary](phase3-results/summary.csv) · [Main cases](phase3-results/cases.csv) · [M1 summary](phase3-m1-results/summary.csv) · [M1 cases](phase3-m1-results/cases.csv) · [Phase 2 comparison](phase2-backtest.md) · [Source review of MyTreade and all 22 PDFs](mytreade.md)

## Using TradeForge

In **Forex → Strategy Lab → Three-Candle CRT**, keep Phase 2 on and check **Compare Phase 3**. Select H4 → M15 with either M3 or M1, or D1 → H1 with M5. Run **Backtest CRT**. Choose MSS or CISD, then a filter and an entry. **Original R** and **Original closed** use the same entry before Phase 3. Include unfilled setups to see rejected signals. The JSON download contains every branch, both pivot sequences for accepted divergences, timestamps, parent zones, limits and executions.

## Historical comparison

January 1, 2024 through December 15, 2026 inclusive. Figures are net R with closed trades in parentheses. One R is the initial distance from entry to stop. A dash means no verified closes. These are independent counterfactual runs on the same 421 feed-specific CRT windows. Do not sum the rows or columns. The CSVs also cover order blocks, inversion gaps and breakers.

### MetaQuotes with both prior SMT and a later child confirmation

| Pair | Path | Shift | Phase 1 level | Phase 2 FVG | Both filters, level | Both filters, FVG |
|---|---|---|---:|---:|---:|---:|
| GBPUSD | H4 → M15 → M3 | MSS | −3.71 (19) | −4.94 (11) | +0.05 (1) | loss under 0.01 (1) |
| GBPUSD | H4 → M15 → M3 | CISD | +6.23 (40) | +0.42 (18) | +1.80 (5) | +1.19 (4) |
| GBPUSD | H4 → M15 → M1 | MSS | −3.71 (19) | −4.94 (11) | — | — |
| GBPUSD | H4 → M15 → M1 | CISD | +6.23 (40) | +0.42 (18) | +0.68 (4) | +3.16 (5) |
| AUDUSD | H4 → M15 → M3 | MSS | −1.32 (16) | −0.87 (10) | −0.05 (1) | — |
| AUDUSD | H4 → M15 → M3 | CISD | +2.04 (45) | +6.21 (15) | +0.56 (2) | +0.27 (2) |
| AUDUSD | H4 → M15 → M1 | MSS | −1.32 (16) | −0.87 (10) | +0.39 (2) | +0.36 (2) |
| AUDUSD | H4 → M15 → M1 | CISD | +2.04 (45) | +6.21 (15) | +0.44 (2) | +0.29 (2) |
| GBPUSD | D1 → H1 → M5 | MSS | −0.31 (2) | — | — | — |
| GBPUSD | D1 → H1 → M5 | CISD | −5.21 (11) | −1.94 (5) | +0.53 (1) | +0.30 (2) |
| AUDUSD | D1 → H1 → M5 | MSS | +2.63 (6) | +1.76 (2) | — | — |
| AUDUSD | D1 → H1 → M5 | CISD | +3.24 (6) | +0.98 (4) | — | — |

GBPUSD M1 CISD had one additional unresolved fill in each of the combined level, FVG and inversion models. All are excluded from returns. Only three GBPUSD CISD windows closed in both the original gap model and the combined M1 gap model. The difference there was +1.77R. On M3 it was +0.55R across three shared closes. The paired AUDUSD CISD gap differences were −0.19R on M1 and −0.40R on M3, each on one shared close.

### Isolating the filters on H4 → M15 CISD gap entries

| Feed | Pair | Phase 2 FVG | Prior SMT only | M3 only | M1 only |
|---|---|---:|---:|---:|---:|
| MetaQuotes | GBPUSD | +0.42 (18) | +1.37 (4) | +0.77 (27) | +5.87 (28) |
| MetaQuotes | AUDUSD | +6.21 (15) | +0.76 (1) | −3.79 (31) | −0.26 (38) |
| Exness | GBPUSD | −0.74 (11) | unavailable | +1.31 (20) | +1.64 (15) |
| Exness | AUDUSD | +0.65 (10) | unavailable | +2.52 (14) | +3.20 (17) |

SMT alone only removes attempts. Its matched difference is zero by construction. Child entries can change the fill, price and outcome. For example, the Exness AUDUSD M3 total rose with more fills, but the seven shared closes earned 0.38R less than Phase 2. The strict nested branch produced only one closed M3 level trade (+0.50R). M1 produced one level (+0.53R) and one FVG (+0.50R) on the same AUDUSD CISD setup. There is too little evidence to rank these variants.

## Rules and scope

The [Word and PDF index](mytreade.md) separates written requirements from implementation choices. These studies extend the two established [Phase 1 CRT paths](three-candle-backtest.md). The Word ladder also names W1 → H4. It lacks an indexed weekly CRT example and is outside these two baseline comparisons. The unspecified 1-5-9 clock, unnamed peers, contrary labels and standalone session strategies are excluded.

* **Prior SMT** follows MyTreade P359–365 and HW-10/11. Trade GBPUSD against EURUSD or AUDUSD against NZDUSD, with a positive relationship. Find the first lower-frame bar that breached C1 during C2. The traded leg's current pivot must be on that bar or later. The same-direction divergence must be confirmed strictly before the original first MSS or CISD and still valid through its close. Never advance to a later shift to rescue a rejection.
* The [existing SMT detector](../../../research_backend/app/smt.py) uses two bars on either side of each pivot, a ±2-bar matching window, opposite changes greater than 0.5 basis points and one extra shared close. Either instrument may lead. Both paired streams must be continuous from C2 through the decision. Only the common trailing history is used, with at most 64 prior middle-frame bars. These quantitative choices are research assumptions. Nine shift attempts lacked continuous paired evidence and 166 lacked a qualifying event. No clock mismatches were recorded at the required windows.
* **Third timeframe** uses the first fresh shift of the same type and direction after the intermediate close. H4 → M15 → M3 follows HW-12. H4 → M15 → M1 and D1 → H1 → M5 chain the Word ladder at P220–225, with M5 examples in HW-12 and HW-17. Prior child bars can establish structure. Only later bars can trigger. Compare the new broken level and four [Phase 2 entries](phase2-backtest.md). A new gap or block needs an impulse from the child stage. A pre-existing zone can flip after the gate. **SMT + third timeframe** requires both in order.
* **Nested zones** is a separate, stricter interpretation of HW-12 and HW-18. Require an aligned higher-frame FVG known before C1, untouched since formation, intersected during C1 or C2 and defended on both closes. After the intermediate shift, use the first defended child retest of the first eligible intermediate OB or FVG, preferring OB on ties. Then require another child shift before placing a limit. This uses a touch rule and records the parent evidence. Full containment is not required.
* **Replay** uses only historical data. The 17:00 New York session, target at the opposite C1 boundary, stop one point beyond C2, five-minute early exit, archived bid/ask fills and zero additional costs match Phases 1 and 2. A missing child candle stops that replay even inside the five-minute quote tolerance. No retroactive fills. An unresolved fill contributes neither a win nor a loss. Across overlapping branches 11 M3/M5 and 34 M1 fills lacked exits. The half-pip sensitivity subtracts five price points per closed trade. These are in-sample comparisons without an independent holdout.

## Evidence and reproduction

MetaQuotes-Demo M15 historical bid candles were captured for all four symbols. The [peer reader](../../../research_backend/app/crt_peers.py) validates file hashes, clock, units and OHLC bounds, requires all four M15 bars for an H1 bar and checks the traded instrument against tick-derived prices. Historical close times stand in for receipt times. The Exness archive lacks these peers and both Exness D1 series lack sufficient uninterrupted history. No cross-feed substitutions are made.

From the project root with the repository Python environment, run the following commands with new output directories. The report is offline. The optional [capture script](../../../scripts/crt_peer_archive.py) requires the matching MetaQuotes-Demo terminal and an empty destination. The existing local capture is under `storage/crt-peers`.

```powershell
python -m scripts.three_candle_report --phase3 storage/replay-phase3
python -m scripts.three_candle_report --m1 storage/replay-phase3-m1
```

The main export has 200 completed comparisons, two coverage exclusions and 14,240 case rows. The M1 export has 120 comparisons and 12,720 rows, including the same H4 SMT-only controls. All original outcomes and returns were checked against [4,210 earlier cases](phase2-results/cases.csv). Join by broker, symbol, frames, confirmation, entry model and C3 opening UTC. For levels the confirmation close arms the limit. For zones use the separate arming time. The summary's `matched_delta_r` compares shared closes against Phase 1, while `same_entry_delta_r` compares against the original entry of the same kind. Zero closes are shown as dashes in the app.

[Phase 3 logic](../../../research_backend/app/crt_confluence.py) · [Replay API](../../../research_backend/app/three_candle_backtest.py) · [Strategy Lab panel](../../../frontend/src/ThreeCandleCrt.tsx)
