# Learning Journal implementation and teaching examples

Part of the [multi-market plan](MULTI_MARKET_IMPLEMENTATION_PLAN.md). The Journal has two audiences. The user learns how TradeForge works, and the system records evidence about its own decisions. Keep learner progress, model-training outcomes and real or simulated portfolio performance separate.

## 1. The learning experience

From any chart, strategy, setting, metric, alert or decision, select **Explain**. The Journal opens beside the current view. Preserve the selected symbol, chart range, time, indicator settings, decision and strategy version. The running system continues independently.

| Action | Experience |
|---|---|
| Learn | Read the plain-language definition, purpose, prerequisites, annotated example, calculation, common mistake and limits. Switch to exact rules and source references for more detail. |
| Show me | Play a short guided example with progressive annotations. Pause, step forward or backward, change speed and return to the original point. |
| Try it | Hide later candles, ask what should happen next and collect the learner's reasoning and confidence. Reveal the rule, outcome and alternative only after submission. |
| Follow live | Watch the same method evaluate on a supported live instrument. Highlight each condition as pending, passed, failed, expired or unavailable. Show the latest evidence time and feed quality. |
| Explain this decision | Show the actual inputs and calculations, alternatives, policy limits and why the final action was selected. A rejection should be as easy to understand as an entry. |
| Save to my Journal | Pin the exact replay, lesson version, chart annotations, question, notes, mistake tags and next review. Link related events and later corrections without overwriting the original. |
| What changed? | Compare old and new rules, the evidence that motivated a change, how it was tested, the effective session and when a rollback occurred. |

When markets are closed, show **Last recorded example** and **Play guided demo**. If no live setup exists, show which conditions are still missing. Label synthetic, archived, live observation, shadow and paper results distinctly. Never present a recorded example as live market activity.

## 2. Coverage across the application

Create a searchable **Methods and Strategies** library inside the existing Learning Journal. Index the full name, abbreviation, aliases, market, horizon, difficulty, prerequisite, source, timeframe, status and strategy version. Allow search in both directions, from a term to examples and from a trade to every method behind it.

| Curriculum | What needs a lesson | Demonstration |
|---|---|---|
| Market basics | Symbols, ISIN, base and quote currency, pip, point, lot, tick, share, price scales, sessions, timezones and holidays | Change the instrument or session and observe the units and calendar change |
| Data and candles | Bid, ask, spread, last price, volume, OHLC, open and closed bars, timeframe aggregation, latency, missing data, adjustment and feed fallback | Build a candle tick by tick and inject an outage or late quote |
| Chart tools | Every indicator, drawing, level and overlay from the actual catalog, including inputs, defaults, formula, confirmation delay and display behavior | Toggle one tool, inspect its source bars and modify one parameter |
| Market structure | Swing pivots, liquidity sweeps, break of structure, change of character, market structure shift, change in state of delivery, order blocks, fair value and inversion gaps, divergence and peer checks | Replay a valid and invalid sequence with synchronized peer charts |
| Forex families | Each CRT phase and combination, NY reversal timing choices, session studies, Midnight variants, London setup and every saved Strategy Builder version | Step through setup, required ordering, invalidation, confirmation, entry and exit or expiry |
| Indian intraday and swing | Opening range, VWAP, trend, relative volume, peer conditions, daily moving averages, breakouts and overnight gaps | Compare a qualified setup to the same pattern with insufficient volume or a stale quote |
| Investing | Statements, earnings, cash flow, debt, ROE, ROCE, valuation, sector comparisons, dividend, split, corporate action, portfolio weight, allocation and benchmark | Link a filing timeline and original calculation to price, holdings and cash |
| Trading and risk | Market, stop and limit orders, fills, slippage, commissions, sizing, minimum R:R, partial exits, trailing stops, daily limits, correlation and emergency controls | Move hypothetical levels and recompute cost, quantity, exposure and skip reasons |
| Performance and research | Realized and unrealized P&L, R, hit rate, expectancy, profit factor, drawdown, benchmark, walk-forward testing, bootstrap, sample size and look-ahead | Rebuild a metric from its ledger and compare a misleading backtest to a causal replay |
| Agent and self-learning | Feature, regime, candidate, ranking, uncertainty, abstention, shadow outcomes, missed trade, avoided loss, drift, promotion and rollback | Replay one decision through every candidate and show why an apparently better rule was rejected |
| Operations and controls | Provider login, recording, health, retries, permissions, schedule, pause, stop, recovery, backup and restore | Demonstrate a simulated disconnection and explain the resulting alert and entry lock |

Use the app's exact implementation when terminology has multiple interpretations. For each formula specify units, rounding, lookback, data source and when its value first becomes knowable. For a non-price concept such as a backup or data lease, use an interactive event timeline or control demonstration and link the affected chart state where relevant.

## 3. Lesson contract and versioning

Each public method, strategy, metric, control and decision reason maps to a stable method ID. One lesson may teach shared mechanics across variants. Each variant must still show its actual parameters, differences, timing and a matching example. A generated heading alone does not count as coverage.

| Required element | Acceptance requirement |
|---|---|
| Identity | Method ID, lesson revision, rule or indicator version, source module, market scope, prerequisites and aliases |
| Explanation | What it measures, why it is used, exact rule, settings, limitations and situations where it fails |
| Worked examples | At least one valid case and one near miss, invalid case or failure. For each strategy family include winning, losing and rejected scenarios. State units and verify arithmetic. |
| Demo | Source-pinned data or deterministic synthetic fixture, availability timestamps, visible range, narration steps, overlay specification, expected states and final result |
| Live binding | Supported event IDs and inputs or a declared research-only reason. Display observed and required values together. |
| Practice | Question, answer rubric, feedback for each choice, confidence, mistake tags and scheduled review |
| Provenance | Original evidence, release and cutoff time, code digest and reviewer. Preserve former versions for past decisions. |

Generate the initial inventory from the indicator catalog, strategy schemas and registered variants, market tools, risk settings, UI actions, alert kinds and rejection codes. Reconcile it with a manual screen walkthrough to catch unlabeled controls and terms. Report coverage separately for definitions, examples, demos, context links and live bindings. Include disabled or historical methods with a clear status.

**Coverage gate** · Every in-scope item must have a definition, checked example, applicable demonstration and working contextual link. Every live-capable method must also have a tested live binding. The build lists missing IDs and fails the release check on omissions, broken references, stale rule digests, unverified calculations or future information in a demo. Show the same coverage report in the Journal.

## 4. Worked examples for the first demonstration

The following cases use invented prices and simplified costs to specify test fixtures. They do not represent historical trades, recommendations or forecasts. The player must show a visible **Synthetic practice** label.

### A. Forex · Spot a bullish fair value gap and check the proposed trade

**Question** · When can the gap be recognized, and what would make this example eligible?

| M1 candle | Open | High | Low | Close |
|---|---:|---:|---:|---:|
| 1 | 1.0994 | 1.1000 | 1.0992 | 1.0998 |
| 2 | 1.0998 | 1.1015 | 1.0997 | 1.1013 |
| 3 | 1.1013 | 1.1018 | 1.1006 | 1.1010 |

1. Start with the first two completed bid candles. On candle 3, label the pattern provisional until close. Ask the learner to mark the high of candle 1.
2. On confirmation, show that the low of candle 3 exceeds the high of candle 1. Shade 1.1000–1.1006. Its width is 0.0006, or six pips at 0.0001 per pip. A gap alone does not authorize entry.
3. For a practice rule requiring a later retest, use a subsequent executable ask of 1.1004. Show a hypothetical long stop at bid 1.0994 and target at bid 1.1026. Gross risk is 10 pips and gross reward is 22 pips.
4. Assume one additional pip of round-trip cost on either outcome. The spread is already reflected in the executable sides. Net reward is 21 pips and net risk is 11 pips. The effective reward per unit of risk is 21 ÷ 11, about 1.91. A minimum of 2.0 rejects this example.
5. Branch the demo to a target of 1.1028. Effective reward is 23 pips and effective risk remains 11, yielding about 2.09. Only the reward check passes. Show which other checks remain. In a third branch make candle 3's low equal 1.1000. The strict gap disappears.

**Live link** · Highlight the actual three source bars, price side, confirmation cutoff and current eligibility. Let the user pin a rejected retest and review what happened later in a separate shadow view.

### B. Indian intraday · Understand VWAP, a reclaim and the daily lock

**Question** · Why did the strategy wait when the price first crossed the line?

1. For a simplified three-bar VWAP lesson, each bar uses typical price equal to (high + low + close) ÷ 3. Use typical prices of ₹100, ₹102 and ₹101, with volumes of 100, 200 and 100 shares. The weighted total is ₹40,500 over 400 shares. VWAP is ₹101.25.
2. Show that bar 2 closed at ₹101, below its running VWAP of about ₹101.33. During bar 3, price crosses ₹101.25. Keep the setup pending. At the third close of ₹101.50, show the reclaim. A separate volume or time filter can still veto it.
3. For this synthetic rule, the next eligible ask is ₹101.60. A stop at ₹100.60 and target at ₹103.80 imply ₹1.00 gross downside and ₹2.20 gross upside per share. With ₹0.05 illustrative extra cost on either outcome, show ₹2.15 ÷ ₹1.05 ≈ 2.05. Check cash, share quantity and limits separately.
4. Simulate 10 shares. Close five at ₹102.60 and five at ₹103.80. The gross result is ₹5 + ₹11 = ₹16. Deduct ₹0.50 in total illustrative costs. The final ₹15.50 net gain counts as one profitable episode. No win is counted at the first partial exit.
5. Replay the next qualifying signal. Show **Daily win target reached** and continue the observation in shadow. Restart the demo before the next session and verify the lock remains. In the alternative branch inject a stale ask and show why no fill is simulated.

**Live link** · Show the configured VWAP window, actual volume basis, exchange session, threshold values, executable quote, fill quantities and lock reason. Use the real Indian fee model for real recorded examples.

### C. Indian investing · Understand valuation and a stock split

**Question** · Did the company become cheaper when its share price halved?

1. Mark a synthetic filing on its publication date. Before that timestamp the new earnings figure is unavailable. With annual earnings per share of ₹20 and a quoted price of ₹400, the illustrative price-to-earnings multiple is 20.
2. Show a holding of 10 shares worth ₹4,000. Apply a two-for-one split, ignoring market movement. The position becomes 20 shares at ₹200, still ₹4,000. Comparable split-adjusted earnings per share become ₹10. The multiple remains 20.
3. Toggle raw and adjusted charts. Show the difference between an adjustment and a realized loss. Reapply the same corporate action ID and verify no additional shares appear.
4. Introduce a later revised filing. Rewind to the original decision and verify the revision is invisible. Let the learner identify why a single valuation ratio cannot establish an investment thesis.

**Live link** · Open the original filing and referenced statement rows, dated portfolio lots and last valid market mark. If an input is missing, show the missing source and suppress the score.

### D. Agent selection · Explain a missed winner

Replay three proposals using one market event. The first fails the cost-adjusted reward check, the second has a missing confirmation and the third conflicts with a portfolio limit. Show **No eligible trade**. Reveal the later rally only after the learner commits a decision. Record the hypothetical outcome as a missed opportunity if a valid simulated entry existed. Repeat with a later decline to demonstrate an avoided loss. Neither outcome changes the original evidence or overrides a hard limit.

## 5. Implementation sequence

| Work item | Build | Proof |
|---|---|---|
| J-01, Phase 0 | Inventory and version IDs, existing topic migration, glossary, coverage report and examples A–D | Every feature has an inventory entry and an explicit content status |
| J-02, Phases 1–4 | Search, contextual Explain links, saved notes, lesson versions and personal history | A strategy decision opens the exact matching explanation after reload |
| J-03, Phases 4–6 | Guided chart player, synchronized peers, blind mode, live follower and portfolio timeline | Rewinding hides later data and annotations. Practice leaves the live chart and order state unchanged |
| J-04, Phases 5–9 | Complete coverage, change explanations, error-based practice, review reminders and release checks | All current methods have verified content, examples and working links. New uncovered methods fail CI |

Reuse [the existing coach](../research_backend/app/coach.py), [practice cards](../research_backend/app/coach_lessons.py), [journal paging](../research_backend/app/journal_pages.py), [indicator catalog](../frontend/src/indicatorCatalog.ts), [blind drill](../frontend/src/LearningDrill.tsx), [Learning Coach](../frontend/src/LearningCoach.tsx) and [replay controls](../frontend/src/ReplayControls.tsx). Preserve the existing journal IDs, notes, review history and scheduled practice described in the [practice guide](PRACTICE_BUNDLE.md).

Store replay steps as references to immutable input snapshots with a maximum visible time per step. The server returns only permitted observations and annotations for blind mode. Use the same evaluator, price scale, timezone and parameter revision as the original decision. Stream live changes into a separate view model so pausing the lesson never pauses the backend. All demos are read-only with respect to trading and can write only learner progress, annotations and notes.

### Release checklist

- [ ] Open every catalog item using its UI link and glossary alias. Confirm the correct market, setting and revision.
- [ ] Run fixture arithmetic and step-state assertions for both passing and failing cases. Hide all future bars, derived overlays, outcomes and answer text before reveal.
- [ ] Demonstrate one genuine live event per supported market with authorized data, or document that verification as blocked. Synthetic playback cannot certify a live binding.
- [ ] Disconnect the feed, switch workspaces, refresh, rewind and restore a saved example. Verify provenance, notes and original evidence remain intact.
- [ ] Confirm practice cannot place, edit or cancel any order. An incorrect answer schedules a personal review without changing a trading policy.
- [ ] Verify keyboard navigation, text alternatives to color, accessible numerical tables and chart labels at desktop and narrow widths.
