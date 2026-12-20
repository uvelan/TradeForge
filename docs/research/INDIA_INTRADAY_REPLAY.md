# Indian intraday entries and five-timeframe replay

## Separate India and Forex agents · Policy v4

[India agent on 2 December](http://127.0.0.1:4180/?agentReplay=2026-12-02&agentMarket=INDIA&agentPace=model) · [Forex agent on 10 December](http://127.0.0.1:4180/?agentReplay=2026-12-10&agentMarket=FX&agentPace=model)

Each market has its own decision policy, target calculations, evidence and optional model override. Both were tested locally with Ollama gemma3:4b. The tuning changed decision logic and prompts. Model weights and live workers were unchanged.

* India prices the stock's 15-minute lead over its sector at the starting stock price for that window. If both this amount and breakout clearance are below estimated round-trip charges, the agent reviews whether the move is already stretched. The model declined TCS on 2 December. Its comment called the sector comparison a lag. The measured lead was positive at 1.18 basis points, worth only about 0.11 times costs.
* Forex calculates the unused portion of the median five-minute range after subtracting the directional impulse. If this is below one round trip and breakout clearance is under 1.5 round trips, the model receives a warning. This is a measure of recent extension, not a forecast of the remaining price movement. The model passed on one losing EURUSD trade on 10 December.

### Development replay, 2–18 December 2026

| Agent | v3 trades | v3 net | v4 trades | v4 wins | v4 gross | v4 charges | v4 net |
|---|---:|---:|---:|---:|---:|---:|---:|
| India | 5 | ₹11.32 | 4 | 4 | ₹41.30 | ₹22.28 | ₹19.02 |
| Forex | 15 | $4.27 | 14 | 11 | $6.11 | $1.57 | $4.54 |

The sample covered 13 dates with varying listings. Each improvement came from a single avoided loss. In a separate [1 December India replay](http://127.0.0.1:4180/?agentReplay=2026-12-01&agentMarket=INDIA&agentPace=model), ICICIBANK earned ₹0.54 and ITC lost ₹0.73, leaving −₹0.19 after ₹2.09 of charges. The [Forex replay](http://127.0.0.1:4180/?agentReplay=2026-12-01&agentMarket=FX&agentPace=model) had no qualifying setup and no inference calls. Both versions returned identical results on this date. Its prices had already supplied historical context. No profitability conclusion follows from this check.

Separate and combined v4 decisions and fills matched on 1, 2, 3, 4 and 10 December. Results use one share or 1,000 FX units, simulated transaction costs and no additional slippage.

## Wednesday, 2 December 2026 · Model policy v3

[Wednesday replay](http://127.0.0.1:4180/?agentReplay=2026-12-02&agentPace=model) · [Thursday replay](http://127.0.0.1:4180/?agentReplay=2026-12-03&agentPace=model)

Open **Full session P&L → Model comparison** for the latest two saved versions. The decision log includes prior stop and target counts for stocks and the earlier declined proposal time for a protected Forex target. Both versions used the installed Ollama gemma3:4b model. Only historical decision inputs, prompts and target management changed. No weights were trained.

### What failed on Thursday

MARUTI's signal closed at ₹13,574. The final candle accounted for the entire ₹18 rise over five minutes. Relative volume was 1.62× and the stock outperformed Nifty Auto by 10.78 basis points over 15 minutes, but the preceding hour gave weaker evidence for continuation. Two of four 15-minute windows reached the ₹18.03 Quick objective at a close. One of those reached it only after a close would have triggered the loss stop. Only one window hit Quick first. Three hit the stop first.

The previous policy bought one share at ₹13,567 at 11:20 IST. The best close gained ₹3 against ₹14.42 in estimated charges. The sixth close triggered a stop. The next open at ₹13,556 produced a ₹25.42 net loss. Policy v3 adds the order of stop and target crossings to the model inputs. It requests a separate risk assessment when at least three windows stop first and no more than two reach Quick at all. Gemma declined this trade.

GBPUSD had a declined buy at 15:05 UTC. The 15:11 buy at 1.29807 used a $0.46 target, reached in just one of four earlier windows. The first close gained $0.30. The next close reversed to a $0.16 gross loss before the protection exit could fill. After the $0.04 recorded spread and $0.08 modeled commission, v2 lost $0.28.

For a fresh Forex proposal within 15 minutes of a declined proposal in the same direction and symbol, v3 caps Range at estimated charges plus the minimum net objective. It recomputes target reach at that level before asking the model. The earlier decline leaves the agent free to pass again. For GBPUSD the capped target was $0.24. The first close triggered an exit and the next open at 1.29837 preserved $0.30 gross or $0.18 net. A price gap could produce a different fill.

### Results including charges

| Session | Market | v2 net | v3 trades | v3 gross | v3 charges | v3 net |
|---|---|---:|---:|---:|---:|---:|
| Thursday | India | −₹25.42 | 0 | ₹0.00 | ₹0.00 | ₹0.00 |
| Thursday | Forex | −$0.28 | 1 | $0.30 | $0.12 | $0.18 |
| Wednesday | India | −₹7.70 | 1 | −₹5.00 | ₹2.70 | −₹7.70 |
| Wednesday | Forex | $0.00 | 0 | $0.00 | $0.00 | $0.00 |

On Wednesday both versions bought TCS at ₹2,536.80 at 14:40 IST and exited at ₹2,531.80 seven minutes later. Three earlier windows hit Quick before the stop. The ₹1.42 net estimate cleared the ₹1.35 minimum by seven paise. The latest five-minute move had already covered 90.9% of its typical range. The best subsequent close gained ₹0.50. Charges comprised ₹1.52 brokerage, ₹0.16 exchange, ₹0.01 SEBI, ₹0.30 GST, ₹0.08 stamp and ₹0.63 STT, using [Zerodha's intraday rates](https://zerodha.com/charges/). Two EURUSD and five GBPUSD candidates failed the reward floor before inference. The best estimated net was $0.04 against a $0.17 requirement.

Wednesday had 3,978 of 4,125 scheduled Indian minutes on 11 Yahoo listings, plus 1,439 MT5 minutes per currency pair. All 2,878 available Forex bars had matching bid and ask observations. No missing bars were filled. Position sizes were one share or 1,000 base units. The simulation excludes additional slippage and Indian bid-ask spread.

On the 3–18 December development sample, v2 and v3 produced −₹6.40 on five trades versus ₹19.02 on four, and $3.67 versus $4.27 on 15 Forex trades each. Only one Indian entry and two Forex exits account for the entire difference. Multiple alternatives were tried. Thursday informed the revision, and Wednesday had previously supplied context for Thursday. The revision was fixed before Wednesday was scored. The Wednesday comparison showed no improvement.

## Thursday, 3 December 2026 · Model policy v2

[Thursday replay](http://127.0.0.1:4180/?agentReplay=2026-12-03&agentPace=model) · [Friday replay](http://127.0.0.1:4180/?agentReplay=2026-12-04&agentPace=model)

The following comparison records v1 and v2. The app shows the latest two saved versions. In **Model decisions**, check the measured flags and target counts alongside Gemma’s comments. Each version runs independently. A declined setup leaves the agent free to evaluate a later proposal. A completed trade imposes a 15-minute cooldown.

### Friday's two GBPUSD losses

* **14:54 UTC**. A 2.6-pip bearish body was followed by a 4.3-pip bullish signal candle two minutes later. The old model interpreted this reversal as continuation. It chose a $0.51 target against $0.26 estimated gross. The first close gained $0.20, then the second lost $0.17. The next open settled at −$0.29 after $0.12 costs. A $0.31 intraminute high was never a confirmed close.
* **15:45 UTC**. The preceding move already covered 7.8 pips of an 8.1-pip median range. Only one of four earlier windows reached the proposed $0.61 target. The best close gained $0.02. The time exit lost $0.15 before $0.12 charges, leaving −$0.27.

Policy v2 skipped both and admitted another GBPUSD proposal at 14:59. Its $0.12 gross gain exactly covered charges. Friday's HDFCBANK trade still earned ₹2.18 net. Friday informed the revision.

### What changed

The Ollama model remains gemma3:4b. No weights were trained. Market-specific prompts now receive the gross estimate and how often each proposed target was reached at a minute close in the four immediately preceding non-overlapping holding windows. These are backward-looking counts, not probabilities.

* Forex flags a directional five-minute move at least 90% of the typical range, or a final body worth at least twice estimated charges after an opposing body of at least that size in the previous four minutes. The model chooses whether to pass. Quick aims for costs plus half the estimated net reward rounded up, capped at the prior Quick target. The entry reward floor remains unchanged.
* India removes Range when it exceeds the gross estimate and fewer than three prior windows reached it. The model can decline or choose Quick. Sector, relative volume and liquidity screening remain active.
* The model's generated explanation can contain mistakes. On Thursday it mentioned whipsaw for EURUSD even though only exhaustion was flagged. The measured move was 100% of the median range. Use the recorded measurements to audit the choice.

### Thursday after costs

| Market | Policy | Trades | Gross | Charges | Net |
|---|---|---:|---:|---:|---:|
| India | v1 | 1 | −₹11.00 | ₹14.42 | −₹25.42 |
| India | v2 | 1 | −₹11.00 | ₹14.42 | −₹25.42 |
| Forex | v1 | 2 | −$0.30 | $0.23 | −$0.53 |
| Forex | v2 | 1 | −$0.16 | $0.12 | −$0.28 |

MARUTI entered at ₹13,567 at 11:20 IST. The best minute close gained ₹3. The sixth close was ₹16 below entry and the next open filled at ₹13,556. Lowering the target from ₹36.06 to ₹18.03 made no difference. The one-share estimate includes ₹8.14 brokerage, ₹0.83 exchange, ₹0.03 SEBI, ₹1.62 GST, ₹0.41 stamp duty and ₹3.39 STT using [Zerodha intraday rates](https://zerodha.com/charges/).

The revised model declined the 14:58 UTC EURUSD short and 15:05 GBPUSD long. With no position or cooldown, it accepted a new GBPUSD long at 15:11, buying 1,000 units at 1.29807. The first close gained $0.30 below a $0.46 target, then the gain reversed. The next open filled at 1.29791. Charges were $0.04 recorded spread plus $0.08 modeled commission.

The replay used 3,973 of 4,125 expected Yahoo minutes across 11 Indian listings and 1,439 MT5 bid bars per currency pair with matching spreads on all 2,878 bars. Missing minutes were left empty. Additional slippage and Indian bid-ask spreads are excluded. Thursday had already provided Friday's warm-up data. The policy was frozen before Thursday was scored.

Several prompt variants were compared using 4–18 December, with varying listing coverage. In the complete development replays, v1 versus v2 produced −₹30.45 versus ₹19.02 on four Indian trades each, and $3.62 on 17 Forex trades versus $3.95 on 14. The revised model also passed on a profitable $0.61 setup on 10 December. This small retrospective test cannot establish profitability.

## Friday, 4 December 2026 · Original model policy v1 and Adaptive comparison

[Friday model decisions](http://127.0.0.1:4180/?agentReplay=2026-12-04&agentPace=model) · [Monday model decisions](http://127.0.0.1:4180/?agentReplay=2026-12-07&agentPace=model) · [Friday rules](http://127.0.0.1:4180/?agentReplay=2026-12-04&agentPace=adaptive)

**Agents → Session replay** distinguishes rules, fresh model runs and saved results. The local model was Ollama gemma3:4b. The live worker monitor remains rule-based. No model has access to accounts, order placement or risk overrides. No weights were trained.

### How the decision is made

Five timeframe pairs generate proposals. The engine requires agreement, liquidity and cost checks and applies position locks, cooldown and loss limits before inference. Each eligible proposal is sent separately. The model sees the proposed direction, participating timeframes, normalized changes of five closed candles, breakout, impulse, range, cost-adjusted estimate, two targets and, for stocks, relative volume and sector performance. No future candles or realized results enter the prompt.

The model can decline, take the smaller profit target or choose a wider target. **Quick** aims for costs plus minimum net reward. **Range** aims for twice the quick target in India and the Adaptive range target in Forex, at least one price step above Quick. Stops, time limits, charges and simulated fills are deterministic. A failed response stops the model run. The report separates the screening target from the model's final target. Model comments are generated explanations and may be inaccurate.

**Run local model** uses the configured local Ollama model. Selecting GPT requires a backend API key and a separate click to send features to OpenAI. No GPT call was made in this test. A completed run replaces the latest local snapshot for matching inputs. Saved comparisons are bound to the session IDs, underlying Adaptive checks, market selection, sizes, capital and cost settings. Opening them makes no inference requests.

### What changed after Monday

On Monday, the original GBPUSD protection rule waited for a profitable move to fade to estimated costs. The first three gross closes gained $0.30, $0.34 and $0.40. The fourth gained just $0.10 against $0.11 costs. Adaptive freezes the target at 75% of the prior median five-minute range, rounded up and subject to a floor of costs plus minimum reward. A $0.47 range set a $0.36 target. Minute three triggered the exit. Its next open matched the close at 1.30039 and settled at **+$0.29 net**. The observed high was unknown in advance.

For India, requiring both a five-minute rise covering charges and a full-cost breakout rejected some otherwise promising entries. Adaptive accepts a breakout worth at least half of charges when net reward reaches 50% of charges, retaining the 25% requirement for a full-cost breakout. The gross exit target is costs plus that minimum. Monday still had no Indian entries. Relaxing the five-minute stretch filter in development admitted two additional losses. Only ITC passed through to Monday's final reward check.

In the 7–18 December development sample, Adaptive versus Targeted returned ₹17.15 versus ₹3.84 and $4.18 versus $3.74. One additional MARUTI gain accounted for the entire Indian improvement. Coverage varied by day. Multiple settings were explored, including fixed Forex targets that reduced total gains. Friday had already provided Monday's historical context. These are retrospective simulations, unsuitable for inferring future returns.

### Friday results with automatic charges

| Instrument | Entry | Exit | Notional | Gross | Costs | Net |
|---|---|---|---:|---:|---:|---:|
| HDFCBANK | 10:19 IST · 861.40 | 10:20 · 864.50 | ₹861.40 | ₹3.10 | ₹0.92 | ₹2.18 |
| GBPUSD | 14:54 UTC · 1.29948 | 14:56 · 1.29931 | $1,299.48 | −$0.17 | $0.12 | −$0.29 |
| GBPUSD | 15:45 UTC · 1.29965 | 15:50 · 1.29950 | $1,299.65 | −$0.15 | $0.12 | −$0.27 |

Gemma chose Range in all three cases. HDFCBANK's first close gained ₹3 against a ₹2.30 target. The first GBPUSD trade reached $0.20 gross at a close against a $0.51 target, then reversed. The second reached only $0.02 at a close against a $0.61 target and expired. Both currency trades had a $0.04 recorded spread and $0.08 commission. EURUSD had no qualifying opportunity. Targeted, Adaptive and the model produced identical Friday net results.

Coverage was 3,976 of 4,125 expected Indian minutes across 11 listings and 1,320 MT5 minutes per pair through 21:59 UTC with verified spreads on all 2,640 quotes. Indian gaps were concentrated near the close, with an earlier BSE RELIANCE gap. No missing prices were synthesized. The previous week included the [24 November exchange closure](https://www.moneycontrol.com/news/business/stocks/stock-market-holiday-today-bse-nse-to-remain-closed-for-guru-nanak-jayanti-14087316.html). This replay uses one share or 1,000 currency units, estimated [Indian fees and taxes](https://zerodha.com/charges/) and no additional slippage.

## Monday, 7 December 2026 · Targeted entries and exits

[Monday replay](http://127.0.0.1:4180/?agentReplay=2026-12-07&agentPace=targeted) · [Tuesday replay](http://127.0.0.1:4180/?agentReplay=2026-12-08&agentPace=targeted)

Use **Full session P&L** to compare Targeted with Managed. Both evaluate all five timeframe pairs. Select a listing and **Play to exit** to follow a trade. The report includes the full day even when playback is paused.

### Tuesday diagnosis

* LT at 10:30 IST gained ₹6 at its first minute close. Managed needed ₹8.94 to start trailing. The price reversed and the loss stop filled at ₹4,181.90 against a ₹4,187 entry. Gross −₹5.10 less ₹4.46 costs gave −₹9.56.
* BHARTIARTL at 11:15 IST gained ₹4.20 by minute ten and ₹5.40 by minute eleven. The trailing exit fired after the gain dropped to ₹1.20. The next open was ₹2,062.80 against ₹2,061.80 invested. The ₹1 gain fell short of ₹2.20 costs, leaving −₹1.20.
* No Forex setup met both timing and confirmation requirements. All 126 signals that reached the trading-hours check fell outside the London and New York overlap. Inside the overlap, none of 50 EURUSD and 42 GBPUSD breakout candidates had four votes. Counts are per timeframe before merging.

### Rule changes fixed before scoring Monday

* India keeps the sector, participation, liquidity, VWAP, breakout and net reward checks. Require a positive five-minute rise worth at least the estimated round trip and at most the median high-low range of the last three five-minute blocks. Take profit at 1.25 times estimated costs or stop at one cost adverse. The holding limit stays at 15 minutes.
* Forex keeps the overlap and requires M15 and H1 agreement. With exactly three votes, the minimum estimated **net** reward is 1.5 times estimated costs. With four or five votes it remains one cost. Exit on breakout failure or when a previously cost-covering close falls back to the estimated cost threshold or below. The time limit stays at five minutes.
* An early exit uses a completed minute close for the decision and the next available **consecutive** minute open for the fill. A missing fill bar invalidates the simulation. The price may move through the threshold. Time expiry uses the final close.

| Day | Market | Rule | Trades | Wins | Gross | Charges | Net |
|---|---|---|---:|---:|---:|---:|---:|
| 8 Dec | India | Managed | 2 | 0 | −₹4.10 | ₹6.66 | −₹10.76 |
| 8 Dec | India | Targeted | 2 | 2 | ₹10.20 | ₹6.67 | ₹3.53 |
| 8 Dec | Forex | Managed | 0 | 0 | $0.00 | $0.00 | $0.00 |
| 8 Dec | Forex | Targeted | 2 | 1 | $0.37 | $0.23 | $0.14 |
| 7 Dec | India | Managed | 3 | 0 | −₹8.20 | ₹5.39 | −₹13.59 |
| 7 Dec | India | Targeted | 0 | 0 | ₹0.00 | ₹0.00 | ₹0.00 |
| 7 Dec | Forex | Managed | 1 | 1 | $0.16 | $0.11 | $0.05 |
| 7 Dec | Forex | Targeted | 1 | 0 | $0.10 | $0.11 | −$0.01 |

Tuesday's revised exits filled at ₹4,193 for LT (+₹1.53) and ₹2,066 for BHARTIARTL (+₹2.00). GBPUSD gained $0.52 and EURUSD lost $0.38. Tuesday informed the changes.

On Monday the five-minute moves for TCS (−₹6.80) and NSE RELIANCE (−₹4.20) opposed the proposed buys. SBIN rose ₹3.60 against a ₹2.80 median range. Managed lost ₹7.08, ₹4.31 and ₹2.20 respectively. Only ITC reached Targeted's final Indian reward check. Its −₹0.23 estimate missed the ₹0.09 minimum.

At 15:30 UTC GBPUSD combined H4 → M15 and H1 → M5 into one buy of 1,000 units at 1.29999, reserving $1,299.99 plus fees. Gross gains at successive closes were $0.30, $0.34, $0.40 and $0.10. The next open at 15:34 filled at 1.30009. The $0.03 recorded spread and $0.08 paper commission exceeded the gain. Waiting to expiry would have earned $0.05 net. This exit reduced Monday's result by $0.06.

### Evidence and limits

Monday had 375 Yahoo minute bars per Indian listing across 11 listings of 10 companies, plus 1,439 MT5 bid bars per currency pair with matching spread observations. Each pair lacked one minute. Earlier context was incomplete in places. No missing candles were interpolated. Default balances are ₹100,000 or $10,000 per listing. Indian costs use one share and [Zerodha intraday fee estimates](https://zerodha.com/charges/) prorated to paise. Forex commission assumes $3.50 per 100,000 units per side rounded up to cents. No additional slippage or Indian bid-ask spread was modelled.

Several variants were explored on 8–18 December, with the eight additional NSE stocks available for 8–11 December. Managed versus Targeted net totals were −₹6.94 on five trades versus ₹3.84 on four, and $3.33 on twelve versus $3.75 on fourteen. Keeping four Forex votes with the revised exit yielded $3.61 during overlap and −$0.13 when either centre was open. Monday had already supplied Tuesday's historical context. This small retrospective comparison cannot establish a profitable strategy. Changes apply only to historical replay.

## Tuesday, 8 December 2026 · Managed exits

[Tuesday replay](http://127.0.0.1:4180/?agentReplay=2026-12-08&agentPace=managed) · [Wednesday replay](http://127.0.0.1:4180/?agentReplay=2026-12-09&agentPace=managed)

Choose **Full session P&L → Net reward checks** to see the estimate at the signal. The table shows candidates before the shared position, duplicate, cooldown and loss checks. **Aligned** remains available as the fixed-exit comparison. No live worker or broker instructions changed.

### The five Wednesday losses

These are counterfactual marks at completed minute closes, after re-pricing the charges at each minute. The best close is a diagnostic and could not have been known at entry. Times are IST for India and UTC for Forex.

| Aligned entry | Best net close | Final net | Managed net estimate / minimum | Finding |
|---|---:|---:|---:|---|
| MARUTI 11:17 buy | −₹3.42 | −₹3.42 | −₹11.92 / ₹3.61 | The largest gross gain was ₹11 versus ₹14.42 costs. Earlier closes were worse. |
| EURUSD 15:30 sell | −$0.05 | −$0.07 | −$0.24 / $0.12 | The small recovery could not pay the spread and commission. |
| EURUSD 15:50 sell | −$0.12 | −$0.55 | $0.02 / $0.11 | The breakout reversed and the bid moved against the short. |
| GBPUSD 13:02 buy | −$0.20 | −$0.34 | $0.09 / $0.12 | The price returned to the breakout level within two minutes. |
| GBPUSD 13:46 buy | $0.09 | −$0.07 | −$0.02 / $0.11 | The second minute was profitable and the gain disappeared in minute three. |

Managed rejected all five and every other Wednesday candidate. Zero trades means no exposure. Wednesday helped shape the estimates, so the result is in-sample.

### Reward and exit logic

The original Aligned filters still apply. At each candidate, use four consecutive fully closed windows ending at the decision. The estimated net reward is the smaller of the average move and a cap, less the current estimated round-trip charge. These estimates are historical heuristics with only four observations. They are not calibrated probabilities or guaranteed returns.

* **India** uses four 15-minute open-to-close moves. The cap is the median of the largest favourable minute-close gain in each window, floored at zero per window. Require at least 25% of the estimated charge in net reward. Exit on a minute close down one estimated charge. After a gain of two charges at a close, exit on a one-charge drawdown from the best close. Maximum hold is 15 minutes.
* **Forex** measures directional movement over four five-minute windows. In each sample, a close down one charge or up two charges ends the sample at the next open. The cap is half the median five-minute high–low range. Require net reward of at least one charge. Actual trades exit when a close returns to or crosses the original breakout level, with a five-minute time limit.
* Round minimums up to at least one price increment at the selected size. A zero fee override retains a one-increment minimum. Missing history invalidates a check. Early exit signals use the following minute's open, so losses can exceed the trigger amount. Fixed time exits use the last close. The 15-minute cooldown starts at the actual fill. For a short, the spread comes from the actual covering quote.

### Tuesday comparison

The replay used 4,125 Yahoo trade candles across 11 cash listings and 2,877 bid candles across two MT5 demo pairs. One EURUSD and two GBPUSD minutes were absent. The opening and closing bids of every available FX candle matched recorded ticks. One share and 1,000 base units were used per simulated fill. [Indian charge assumptions](https://zerodha.com/charges/) include brokerage and estimated taxes. Forex uses the buy-leg spread and the app's modeled commission. No slippage or Indian bid–ask cost is included.

| Market and rule | Trades | Wins | Gross | Charges | Net |
|---|---:|---:|---:|---:|---:|
| India, Aligned | 5 | 2 | −₹6.95 | ₹9.10 | −₹16.05 |
| India, Managed | 2 | 0 | −₹4.10 | ₹6.66 | −₹10.76 |
| Forex, both rules | 0 | 0 | $0.00 | $0.00 | $0.00 |

* LT lost ₹9.56 after the 10-minute stop, improving the fixed exit by ₹2.89. BHARTIARTL lost ₹1.20 after a 13-minute trailing exit, giving up ₹1.80 versus the original exit. The post-selection exit change saved ₹1.09 overall. Skipping HDFCBANK, ITC and SBIN saved another ₹4.20 net across those three outcomes.
* Forex had 64 EURUSD and 62 GBPUSD candidates rejected by the overlap check. None reached the reward filter. Tuesday did not exercise the Forex exit change. The separate 10 December EURUSD replay includes a verified early exit at 13:02 UTC.
* Tuesday was scored with frozen rules. It was already present in earlier panel studies and supplied Wednesday's warm-up. Multiple candidate rules were compared during development. A fresh forward sample is necessary before drawing conclusions about profitability.

## Wednesday, 9 December 2026 · Aligned replay

[Open the expanded Wednesday replay](http://127.0.0.1:4180/?agentReplay=2026-12-09&agentPace=aligned). The replay includes 11 Indian listings (10 companies) and two Forex pairs. Choose **Full session P&L** to compare Aligned, Screened and Combined using the same instruments. Do not add results across strategy rows.

### Review of Thursday

The primary Indian watchlist contained two companies. The two RELIANCE venues each lost their remaining two candidates at the agreement check. Of the three INFY candidates left after VWAP and session checks, two lagged Nifty IT and one traded at only 1.08 times its historical volume. The 1.2 threshold blocked it. All three had breakout distances below the fee estimate.

Forex fell from $2.20 to $1.57 after fees. EURUSD improved from $1.30 to $2.52 while GBPUSD went from $0.90 to −$0.95. At 13:48 UTC, GBPUSD cleared the prior extreme by $0.04 against a $0.12 fee estimate. Screened skipped that $0.16 winner. Its next eligible trade at 13:51 lost $0.34. Combined with the earlier $0.61 loss this triggered the pause. The old 14:35 winner worth $1.49 was among the trades missed. The pause changes the sequence, so comparing only the rejected trades would be misleading.

### Changes tested

Both markets still scan all five direction and trigger pairs. The last fully closed M15 and H1 must support the side, within the prior three-vote India and four-vote Forex requirements. With hourly candles anchored at 09:15 IST, India cannot meet this requirement until 10:15 IST. In India the close must be above the estimated session VWAP and no more than the most recent 15-minute high–low range away. The earlier Screened rule required a VWAP touch. All sector, volume, turnover, size, transaction cost, spacing and loss checks remain. Historical simulations use one share or 1,000 Forex units per trade, with fixed 15-minute Indian and five-minute Forex exits.

The selection compared multiple entry conditions and holding windows over 10–18 December and non-Wednesday panel dates. The rules were fixed before scoring 9 December. The panel had appeared in prior studies and Wednesday provided warm-up history for Thursday. These retrospective results are subject to selection bias.

| Wednesday scope | Screened net | Aligned trades | Gross | Estimated costs | Aligned net |
|---|---:|---:|---:|---:|---:|
| RELIANCE and INFY | ₹0.00 | 0 | ₹0.00 | ₹0.00 | ₹0.00 |
| Eight additional Indian equities | −₹7.12 | 1 | ₹11.00 | ₹14.42 | −₹3.42 |
| EURUSD and GBPUSD | −$1.03 | 4 | −$0.59 | $0.44 | −$1.03 |

The new India rule skipped SBIN's ₹3.70 loss. MARUTI beat Nifty Auto by 17.69 bps with 1.35× relative volume. Its gross move still fell short of costs. On INFY the final three checks recorded 0.49×, 0.77× and 0.85× relative volume. The last also lagged the sector. Both RELIANCE listings lacked three agreeing frames. The older Combined rule without the participation checks earned ₹0.64 on the original watchlist that day, so filtering had an opportunity cost.

Both Forex rules took the same four trades. Two breakouts reversed. Two moves were positive before charges but each lost $0.07 after fees. Pauses stopped new entries on each pair after two losses. No changes were made to recover these losses using hindsight.

### Scope and interpretation

* On the original watchlist over the eight dates, India changed from zero trades to one trade worth ₹2.73 on 11 December. On the separate eight-stock comparison over 8–11 December, 14 trades and −₹39.04 changed to nine trades and −₹15.20. These totals have different universes and date ranges.
* Across the eight Forex dates, Aligned earned $0.91 on 30 trades versus $0.18 on 33 trades for Screened. The $0.73 difference came entirely from avoiding 15 December trades. Thursday and Wednesday were unchanged.
* Fresh Yahoo candle checks matched the additional eight stocks for 8 and 9 December. Wednesday had 4,125 Indian minute candles and 2,879 matched MT5 demo bid minutes, with one missing EURUSD minute. No interpolation was used. Fees follow the assumptions below. The replay omits slippage and Indian bid–ask costs. Realized profit remains unproven.

## Update for Thursday, 10 December 2026

[Open Screened · 5 pairs](http://127.0.0.1:4180/?agentReplay=2026-12-10&agentPace=screened) and select **Full session P&L** to compare the prior Combined rule and inspect Indian candidates. Each variant runs its own schedule. A rejection can free a later entry or change the loss pause.

The market-specific filters below were chosen on 11 and 14–18 December and the non-Thursday sessions of the separate NSE sample. The 10th was scored with fixed rules. Its candles had already supplied context for the 11th, and the earlier panel study included the 10th. This is a retrospective comparison with selection risk.

### Why the Indian losses persisted

On 11 December, both INFY entries had high five-minute volume (2.36× and 2.95×) and beat [Nifty IT](https://www.niftyindices.com/Factsheet/ind_nifty_it.pdf) by 0.99 and 7.89 basis points over the prior 15 minutes. Yet their closes exceeded the breakout levels by only ₹0.10 and ₹0.30 against ₹1.27 estimated charges. Neither reached a profitable subsequent minute close. On the other three development days with panel observations, 15 of the 24 losing pullback trades cleared their breakout by less than the estimated fee. Nine failed the volume threshold and four underperformed their benchmarks. These counts overlap. None of the 24 failed the one-share turnover or capacity tests.

### Screened replay rules

* Keep the Combined VWAP pullback, agreement, shared position, cooldown and loss limits. Both markets must also close beyond the breakout level by at least the estimated round-trip cost in account currency at the requested size. This tests the strength of the move already made. It does not predict the subsequent return.
* India requires a strictly positive difference between stock and benchmark close-to-close returns over 15 minutes. Use synchronized minute closes and reject gaps. The main comparisons use Nifty IT for INFY and [Nifty Energy](https://niftyindices.com/Factsheet/ind_nifty_energy.pdf) for both RELIANCE listings. The panel also uses Nifty Bank, Auto, FMCG and Infrastructure. These are fixed benchmark proxies and can contain the target stocks.
* Divide the five-minute volume by the median volume for the identical five minutes over five earlier saved weekday sessions of the same listing in the prior nine calendar days. Require at least 1.2×. Reject incomplete reference windows and zero denominators. Never substitute volume from the other exchange.
* Require median minute turnover over those five minutes of at least ₹10 lakh, using close times shares traded. Requested size may consume at most 1% of the volume of the smallest minute. This is a liquidity proxy. The data cannot establish the available quantity at the touch, spread or execution slippage.
* For Forex, the new cost threshold uses the last known spread when the candle closes, before the entry. Realized charge estimates use the observed buy-leg spread plus modeled commission. The overlap window, impulse and five-minute exit remain unchanged. Neither market submits orders.

### Verification and limits

| Thursday group | Combined | Screened | Screened gross | Charges | Screened net |
|---|---:|---:|---:|---:|---:|
| INFY and RELIANCE | 2 trades, −₹5.84 | 0 trades | ₹0.00 | ₹0.00 | ₹0.00 |
| Eight other NSE names | 4 trades, −₹16.51 | 1 trade | −₹2.90 | ₹1.20 | −₹4.10 |
| EURUSD and GBPUSD | 12 trades, +$2.20 | 7 trades | $2.34 | $0.77 | $1.57 |

INFY at 10:16 IST lagged its benchmark by 5.75 bps with 0.38× volume. At 11:31 it led by 4.43 bps with only 1.08× volume. The 11:37 candidate also lagged. Neither RELIANCE listing passed the original agreement stage. Two missing benchmark minutes on Nifty Energy therefore did not cause a missed RELIANCE trade. In the separate sample, SBIN at 12:10 IST passed all checks and still lost ₹4.10 including fees.

Across all seven main dates the revised cash rule made zero trades. Across 32 panel sessions it lost ₹39.04 on 14 trades with three wins, versus a ₹210.21 loss on 32 trades before screening. Gross was still −₹5.45 and modeled costs were ₹33.59. No profitable Indian edge was demonstrated. For Forex the six development dates improved from −$1.41 to −$0.36. Thursday reduced that apparent improvement by $0.63. Seven-date net moved from $0.79 to $1.21 while trade count fell from 44 to 29.

Thursday included 1,125 Indian trade minutes and 2,874 matched MT5 bid minutes. One EURUSD minute and five GBPUSD minutes were absent. Missing minutes were never interpolated. All screened entries and exits reconciled to the source candles. Fixed one-share and 1,000-unit sizes, [estimated Indian charges](https://zerodha.com/charges/) and simulated Forex commission are unchanged. A single $1.42 EURUSD trade provided most of Thursday's $1.57 net.

To prepare the extra evidence for already captured Yahoo sessions, run the following from the project root with the project Python environment. The importer also fetches earlier reference sessions. The replay reads digest-checked files locally.

```powershell
python -m scripts.replay_participation 2026-12-10 2026-12-18 INFY.NS RELIANCE.NS RELIANCE.BO
```

## Prior Combined rule study

**Decision for TradeForge** — Keep the combined schedule as a historical experiment. It fixes duplicated exposure. The current evidence does not support trading either entry rule with real money.

[Open Friday](http://127.0.0.1:4180/?agentReplay=2026-12-11&agentPace=combined) · [Open Monday](http://127.0.0.1:4180/?agentReplay=2026-12-14&agentPace=combined)

## Why the previous rule failed on Monday, 14 December 2026

The five pair simulations each had their own position, timer and loss counter. Adding their ledgers overstated independent opportunities. A higher candle can also contain the same move as the lower trigger. Three or four agreeing frames are correlated observations.

* All three Indian buys closed below the broken level. The BSE RELIANCE trade at 13:50 IST overlapped the NSE trade at 13:59. Both prices were below their venue's estimated VWAP. The BSE capture also had an earlier missing minute, so its estimate was incomplete. INFY at 13:35 was below VWAP too. Their best subsequent minute closes never earned the estimated cost.
* Four of 15 Forex rows repeated the same symbol, side and timestamp. EURUSD buys repeated at 04:10 and 04:30 UTC, GBPUSD at 04:00 and 04:30. The 15 rows represented 11 distinct entries before any cooldown. Twelve rows were early buys from 04:00 to 04:35 UTC. Five had positive gross returns below charges, one was flat, four lost their breakout and two declined while staying above the breakout level.
* The three weekly-direction shorts lost $2.17 of the $3.78 total. They sold after large four-hour moves and then faced adverse moves within five minutes. All three remained below their prior breakout levels. A weekly trend and a five-minute profit target answer different questions. The replay uses a time exit and has no guaranteed target.
* Across the 18 original rows no **minute close** was profitable after the modeled fees. This observation cannot establish whether a limit order would have filled within a candle.

The combined schedule took zero Indian and six Forex trades on Monday, with two Forex wins and a net loss of $0.36. These were different entries. The shared lock alone produced four Forex trades and lost $0.33. Monday informed rule development.

## Indian research and how it changes the design

| Evidence | Application and boundary |
|---|---|
| [SEBI, individual intraday cash trading, July 2024, pp. 3–4](https://www.sebi.gov.in/sebi_data/attachdocs/jul-2024/1721818140715.pdf) reports losses for 71% of individual traders in FY23 and 80% of those trading more than 500 times a year. Costs increased losses for loss-makers by 57%. | Report after-cost outcomes and a shared per-symbol loss pause. These statistics describe historical participants and do not forecast this algorithm. |
| [Sampath and Gopalaswamy, 2020](https://journals.sagepub.com/doi/10.1177/0972652720930586) find high activity around the open and close and a relationship between volume and price movement on the NSE. | Reset features at each regular session. Compare volume against the same time of day across prior days in future research. Today's volume alone can confuse seasonality with information. |
| [Intraday liquidity patterns in Indian stock market](https://www.sciencedirect.com/science/article/pii/S1049007813000596) finds that high volume can coincide with wide spreads in NIFTY stocks. [NSE Indices methodology, impact cost](https://archives.nseindia.com/content/indices/Method_NIFTY_Equity_Indices.pdf#page=297) relates execution cost to order size. | A volume spike gives no assurance of a cheap fill. The Indian data contains trades only. The results omit the bid–ask spread, slippage and market impact. Record contemporaneous bid, ask and depth before validating larger sizes. |
| [Wang and Gangwar, 2025 working paper](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5198458) tests multiple opening ranges and volume thresholds on Tata Motors. The reported bootstrap tests lack strong evidence of an advantage. | Treat an opening range breakout as a comparator. One name and selected variants do not justify deploying a universal opening rule. |
| [Zerodha's VWAP explanation](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-mw/articles/what-does-the-average-price-on-kite-3-market-depth-mean) describes the volume-weighted price benchmark. | Use a bar approximation, weighting each minute's mean high, low and close by volume. It can differ from trade-level VWAP. A benchmark by itself does not predict direction. |
| [NSE closing auction FAQ, effective 7 December 2026](https://nsearchives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf#page=4) separates the continuous market from the eligible closing auction. | The test uses the regular 09:15–15:30 IST cash capture. Exit by 15:15 is a research buffer. No closing-auction fills are assumed. |
| [Reserve Bank of Australia, intraday turnover and volatility](https://www.rba.gov.au/publications/bulletin/2007/dec/1.html) describes activity around the London and New York overlap, particularly for AUD/USD. | Test the overlap as a Forex hypothesis. It establishes no EURUSD or GBPUSD trading edge and offers no basis for an Indian cash session filter. |

## Frozen rules

The 15m → 1m, 1h → 5m, 4h → 15m, daily → 1h and weekly → 4h pairs generate candidates from completed bars. A directional lower candle must close through its predecessor with a body at least half its range. The parent range must cover twice the decision-time cost estimate. Intraday windows start at the session boundary. Daily and weekly inputs are the last completed provider day and prior calendar trading week.

**India** — Long only, with three of five higher frames bullish. Require at least 20 contiguous minutes from the open, positive cumulative volume, a close above estimated VWAP and a low at or below that same estimate in the last 15 minutes. This is a proximity test against the current benchmark. It does not require a historical crossing of the then-current VWAP. Enter at the next open and exit after 15 minutes.

**Forex** — Four of five frames must agree. Require both local clocks in [08:00, 16:00), using London and New York daylight-saving rules. Use three non-overlapping five-minute ranges ending at the decision. Their median must cover twice the estimated charge. The latest five-minute move must be in the selected direction and no larger than that median. Hold for five minutes. The ranges measure price activity, not order-book liquidity.

**Execution** — Reject simultaneous opposite directions. Merge matching entries at the same time. Attribute them to the longest qualifying trigger, preferring NSE on a tie. Link identical cash ticker strings across NSE and BSE for exposure limits, keeping prices and balances per venue. This works for the matched RELIANCE symbol in the sample. Generalizing to different aliases requires verified ISIN mapping. Use one position per symbol, wait 15 minutes after exit and pause after two consecutive net losses across all five pairs. Each remaining single-pair row is diagnostic. Never add those rows to the combined ledger.

## Previous Friday, 11 December 2026

The five development sessions were 14–18 December. The revised code was fixed before scoring the 11th. Friday had already supplied earlier context to Monday, so this is a retrospective check with overlapping history. It cannot substitute for a chronological forward test.

| Scope | Trades | Wins | Gross | Charges | Net |
|---|---:|---:|---:|---:|---:|
| India, shared lock only | 4 | 1 | −₹0.20 | ₹5.31 | −₹5.51 |
| India, combined | 2 | 0 | −₹3.70 | ₹2.54 | −₹6.24 |
| Forex, shared lock only | 4 | 0 | −$0.21 | $0.45 | −$0.66 |
| Forex, combined | 9 | 5 | $1.95 | $1.04 | $0.91 |

Seven redundant same-time candidates were merged, 13 were blocked by open positions and 22 by cooldown. All 1,125 Indian minutes came from Yahoo for RELIANCE on two exchanges and INFY on NSE. Both MT5 demo pairs provided 1,320 bid candles through 21:59 UTC. The final 120 UTC slots per pair were unavailable. Opening and closing bids matched the recorded ticks on all 2,640 available minutes. No trade used the missing window.

At 13:30 and 14:06 IST, INFY entered at ₹1,211.50 and ₹1,212.70. Breakout clearance was ₹0.10 and ₹0.30, and the best subsequent close gained ₹0.70 and ₹0.60. Each trade cost ₹1.27. The second candle path reached a higher intraminute price but gives no guaranteed exit. Two Forex shorts at 14:44 UTC made $1.28 combined. Removing both would leave −$0.37. The two currency pairs share dollar exposure.

One share or 1,000 currency units per fill. [Zerodha intraday estimates](https://zerodha.com/charges/) include brokerage, exchange fees, GST, SEBI, stamp duty and STT prorated to paise. Actual invoices can differ. Forex uses the recorded spread on the buy leg and a paper commission of $3.50 per 100,000 per side rounded up to cents. At this size commission was $0.08 per round trip. No live orders were sent.

## Separate Indian comparison

Eight additional NSE stocks, 8–11 December 2026, four sessions per stock. The 7th supplied prior intraday context. The sample contains 11,999 of 12,000 evaluation minutes. BHARTIARTL was missing one minute on the 10th. The combined rule abstains once its session prefix is incomplete. This panel tests different symbols but includes common market dates and is not a forward sample.

| Same three-frame agreement and shared risk limits | Trades | Wins | Gross | Costs | Net |
|---|---:|---:|---:|---:|---:|
| Shared lock only | 65 | 16 | −₹21.90 | ₹223.49 | −₹245.39 |
| Close above VWAP | 47 | 9 | −₹32.25 | ₹165.93 | −₹198.18 |
| VWAP pullback | 32 | 4 | −₹106.60 | ₹103.61 | −₹210.21 |
| Above VWAP and the first 15-minute high with volume confirmation | 38 | 8 | −₹118.45 | ₹141.19 | −₹259.64 |

The opening-range comparator requires the latest five-minute volume to reach the median of the preceding three five-minute windows. The pullback version lost about ₹6.57 per trade versus ₹3.78 for the shared lock alone. Fewer trades reduced total losses while per-trade performance deteriorated. One share per order gives higher-priced stocks more rupee exposure. MARUTI contributed −₹121.15 of the pullback total. Even excluding it leaves −₹89.06. Other stocks were HDFCBANK, ICICIBANK, SBIN, TCS, ITC, BHARTIARTL and LT.

## What to test next

1. Keep the shared exposure controls. Evaluate a **no-trade baseline** alongside every rule. None of the tested Indian variants cleared costs.
2. Record synchronized quotes and depth, normalize order sizes to common capital risk, and compare stock returns to a timestamp-aligned sector index. Treat the benchmark as a price series and use actual stock volume for participation. Test a predeclared minimum movement net of spread, taxes and slippage.
3. Freeze candidate definitions before the next chronological block. Separate development and evaluation dates, include quiet and volatile regimes, and account for correlated symbols and days. Track net expectancy, drawdown, cost per trade, return on deployed capital and sensitivity to adverse fills. Report every variant including zero-trade sessions.
4. Keep any simulated improvement in research until it survives unseen sessions, realistic fills and a comparison against doing nothing. Do not infer safety from the single positive Forex day.
