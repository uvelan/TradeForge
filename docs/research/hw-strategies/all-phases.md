# MyTreade · combined historical replay

**The full combination produced only three closed M1 trades and two closed M3 trades.** All were MetaQuotes GBPUSD H4 → M15 CISD setups. One more M1 fill had no verified exit. These samples are too small to establish an improvement. The standalone Silver Bullet results also varied across instruments and feeds.

[Session results](phase4.csv) · [Combined comparisons](combined.csv) · [Phase 3 evidence](phase3-backtest.md) · [Written rules and the 22 PDFs](mytreade.md)

## Where to find the studies

Open **Forex → Strategy Lab → Three-Candle CRT**. The modes share a pair, archive and inclusive FX date selection.

| Mode | What to inspect |
|---|---|
| CRT | Compare the Phase 1 level with Phase 2 FVG, OB, inversion gap and breaker limits. Enable Phase 3 for prior SMT, a third timeframe, both, or nested zones. |
| Sessions | Backtest standalone M1 sweeps and gap retests. Change between MSS and CISD. The illustrated H1 high short appears under MSS. |
| All phases | Compare the original models with session filters, the 62% limit, premium/discount and three IPDA horizons. Select a row for its ledger. **Show all windows** includes missing data and rejections. **Inspect Phases 1–3** opens the detailed controls. |
| Phase 6 review | Search the 93 chart groups by PDF, market or rule. Seven additional written topics are searchable without an assigned chart. **Save chart note** writes a source-labelled entry with rule tags to the Learning Journal. It requires a note and creates no trading signal. |

In the chart drawing editor select a Fibonacci drawing, then **Fibonacci levels**. Each drawing retains its two anchors and preset. Standard preserves 0.618 and 0.786. The three W16 options use 0/0.5/1, 0.5/0.62/0.705/0.79 and 1/0/−1/−2/−2.5/−4. Extensions are visual only.

## Combined results

From January 1, 2024 through December 15, 2026. Each cell shows net R and closed trades in parentheses. R is the return divided by initial stop distance. All rows simulate their own execution. A repeated setup can appear across rows, child frames, modes and feeds. Do not add results together.

| MetaQuotes GBPUSD, H4 → M15 CISD | M3 child | M1 child |
|---|---:|---:|
| Phase 1 level | +6.23 (40) | +6.23 (40) |
| Phase 2 gap | +0.42 (18) | +0.42 (18) |
| Prior SMT and child gap | +1.19 (4) | +3.16 (5) |
| All phases | +1.30 (2) | +3.04 (3) |

**All phases** applies the following rules in order.

1. Phase 1 requires a prior key level, C1 tap, C2 single-sided sweep and inside close. Keep the first middle-frame MSS or CISD.
2. Use the Phase 2 directional FVG entry rule on the child frame. Phase 3 requires active paired SMT strictly before the middle shift and a later child shift of the same type. The child FVG arms at or after that second shift. The original middle-frame limit need not fill.
3. Phase 4 requires both arming and first executable fill in one W13 window. A resting limit expires at the earlier of session close and the CRT cutoff. An open trade retains the original stop, target and C3 exit deadline.
4. Phase 5 requires a long limit at or below the C1 midpoint, or a short at or above it. The independent 62% limit, IPDA sweeps, stricter nested gaps and standalone Silver Bullet models remain separate comparisons. Combining several different limit prices in one order would change the experiment.
5. Phase 6 limits replay to the supported instruments and validated historical inputs. Only MetaQuotes provides both same-feed peers. Exness omits SMT-dependent rows. Journal and illustration tags cannot change outcomes.

Neither AUDUSD nor the daily path produced a closed combined trade. Exness daily history failed the consecutive-bar requirement for both pairs. The 270-row export includes these two coverage statuses. Its 104 repeated control summaries matched Phases 1–3 on setup, confirmation, fill, exit and win counts, net R, drawdown and pips. All tests use historical event time and archived spreads, with no extra commission or slippage. None of the results are an independent holdout.

### Phase 4 · session experiments

Use America/New_York with daylight saving and half-open windows. W14 specifies New York. Using it for W13 is an assumption because the screenshot omits the timezone. The [session replay](../../../research_backend/app/crt_sessions.py) uses complete minute bars for the reference and stops on missing minutes. It records one attempt per window, variant and confirmation.

* **Asia sweep** freezes the previous evening's 20:00–00:00 range, then looks for a single-sided sweep and reclaim in London 02:00–05:00 or NY AM 07:00–11:00. The sweep supplies direction. No separate PO3 phase or discretionary bias is inferred.
* **Silver Bullet** uses 03:00–04:00, 10:00–11:00 and 14:00–15:00. Strict tests a sweep of the preceding 15 completed M1 bars in the window. Early sweep also admits the preceding 15 minutes. Both use the first qualifying sweep, then an in-window confirmation and directional gap. A separate M15 confirmation was unspecified and is omitted. Only the illustrated version requires a prior completed H1 high sweep, short MSS and 3R target.
* The resting limit uses the gap's near edge on subsequent quotes. The stop sits one point beyond the sweep. The default target is the opposite reference edge. Pending limits expire at window end. Time exits use the first quote in the following minute if present. Unresolved fills are reported and excluded. These are model choices where the notes leave execution unspecified.

The 76 session comparisons produced 4,288 closed model outcomes and seven unresolved fills. Results overlap. For example, the strict 10:00–11:00 CISD model lost 37.15R on 80 MetaQuotes GBPUSD closes and 17.72R on 77 Exness closes. AUDUSD MSS in the same window returned +8.64R on 32 MetaQuotes closes and −8.23R on 46 Exness closes.

### Phase 5 · independent range experiments

The [range replay](../../../research_backend/app/crt_ranges.py) fixes the measured leg from the C2 sweep extreme to the best C3 extreme through the original confirmation. The limit is 62% back toward the origin, rounded to the nearest 0.00001 point with ties upward. A level already passed at the decision is excluded. Premium/discount uses the C1 midpoint separately.

For IPDA the reference is the rolling high or low over 20, 40 or 60 complete FX weekdays preceding the day containing C2. A missing weekday or quote interruption over five minutes makes the affected horizon unavailable. Each model requires C2 to breach and reclaim the relevant old extreme before accepting the Phase 2 gap. The prefetch is 100 calendar days. The original 40-day CRT warmup is unchanged. Excluding repeated M1 controls, only eight, four and one trades closed respectively. Those horizons are highly sensitive to missing history.

### Phase 6 · review and coverage

[Review metadata](../../../research_backend/app/crt_review.py) marks HW-8 as a duplicate of HW-7. Ambiguous peers, 1-5-9 timing, mitigation blocks, reversal labels and other incomplete topics stay searchable. Only GBPUSD and AUDUSD are executable in the historical simulator. EURUSD and NZDUSD are comparison candles only. Additional markets need verified price units, history and session rules. MNQ additionally needs contract and roll handling. The BTCUSDT chart alone supplies no verified replay archive. There is no live order route.

## Reproduce locally

Use the repository Python environment and the verified archives described in [Phase 1](three-candle-backtest.md) and [Phase 3](phase3-backtest.md). Use fresh output filenames. The raw quotes, peer capture and personal journal are local data.

```powershell
python -m scripts.crt_phase_report storage/session-replay.csv
python -m scripts.crt_phase_report --integrated storage/combined-replay.csv
```

The session API takes broker, symbol, start and end at `POST /research/api/three-candle-crt/sessions`. For the combined study, use `POST /research/api/three-candle-crt/backtest` with the same fields plus frames, child_frame and true values for phase2, phase3 and expanded. The source index is available at `GET /research/api/three-candle-crt/examples`. JSON downloads include the attempt-level evidence and archive hashes.
