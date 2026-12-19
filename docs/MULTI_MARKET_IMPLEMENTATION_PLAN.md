# TradeForge multi-market implementation plan

**Goal** · Start the system once. While the host and TradeForge service are running, it monitors markets, evaluates strategies, manages positions, explains decisions and learns from completed outcomes. Closing the browser, reaching a clock time or finishing a recording leaves the service running.

**Status** · Proposed work against repository baseline `3f02451` and the local profile inspected on 18 December 2026. [Implementation backlog](MULTI_MARKET_BACKLOG.csv) lists dependencies, effort and acceptance evidence. The proposals below do not enable trading, install services or change the active profile.

**Learning Journal** · Every feature ships with an explanation, worked examples, a guided demonstration and a contextual link from the app. See the [curriculum, chart walkthroughs and acceptance tests](LEARNING_JOURNAL_IMPLEMENTATION.md).

### Milestones and estimates

| Phase | Result the operator can verify | Engineer-days |
|---|---|---:|
| 0 | Restore an isolated copy and see missing market evidence | 4–6 |
| 1 | Leave the backend running and reconnect from the browser | 9–14 |
| 2 | Follow four instruments through feed rotation and venue closures | 12–19 |
| 3 | Run risk-controlled FX and Indian intraday paper trading | 12–19 |
| 4 | Follow decisions on charts and receive alerts | 8–13 |
| 5 | See every compatible strategy evaluated with a reason for each exclusion | 14–24 |
| 6 | Carry swing and investment holdings across sessions | 14–24 |
| 7 | Compare the agent's choices against fixed strategies | 11–18 |
| 8 | Review validated changes and roll back a paper policy | 12–20 |
| Journal, throughout | Learn, replay, practice and follow every method in context | 19–35 |
| 9 | Verify sustained operation and recover from failures | 8–13 |
| 10 | Qualify a broker integration and supervise a pilot | Estimate after broker review |

**Planning range** · 123–205 engineer-days for the paper platform and learning library, roughly 25–41 five-day weeks for one full-time engineer. These are planning estimates including implementation and tests. They exclude provider onboarding, waiting for forward evidence, data licensing, external review and real-money integration. Re-estimate after counting methods in Phase 0 and measuring the first mixed-market pilot. Sparse data may keep a strategy in research indefinitely.

## 1. What the user will experience

1. Open **Operations**. See whether the backend, database, feeds, account sessions, market calendars and saved strategies are ready. The dashboard shows exactly what needs attention for each venue.
2. Choose up to four active intraday instruments across Forex and Indian cash equities. Select them manually or let the agent shortlist them from a wider research universe. Set the risk budgets, minimum reward per unit of risk, daily win target, attempt limit and notification channels. Start with live quotes and simulated fills.
3. Every compatible strategy evaluates the same available evidence. Each instrument shows what qualified, what failed, the proposed entry, stop, target and costs, and why the agent acted or waited. Conflicting strategies cannot independently spend the same capital.
4. After the configured number of profitable closes on an instrument, new intraday entries stop for that instrument for the session. Other instruments continue. The locked instrument keeps collecting evidence and simulating alternatives. A day with no valid opportunity is a valid result.
5. Separate swing and investment portfolios hold positions across sessions. The agent reviews company filings, valuation, price action, portfolio exposure and upcoming events. A trading cutoff never liquidates long-term investments.
6. At each market close or configured strategy review boundary, the system reconciles positions, publishes a report and evaluates changes. At the next eligible session it loads the best validated version available. If evidence is weak, it keeps the existing version and says why.
7. Select **Explain** on any term, chart mark, order, rejection or agent recommendation. Read the rule, inspect the actual numbers, step through a worked example and follow the same condition live when eligible. Save notes or take a blind exercise without disrupting the running system.

### Decisions for the first release

| Question | Proposed behavior |
|---|---|
| How long does it run? | No product-level expiry. Continue until explicitly stopped or the host becomes unavailable. Resume from durable state after Windows or process restart. |
| What does four symbols mean? | Four active intraday instruments total by default, in any supported mix. A peer-only data subscription cannot open a position. Background screening and existing holdings have separate capacity budgets. |
| Which instruments first? | Start FX validation with EURUSD, GBPUSD, AUDUSD and NZDUSD. Start India with NSE and BSE cash equities. Test each four-symbol FX set and mixed sets. Add other currencies only after conversion and sizing tests. Derivatives require their own contracts and risk model. |
| Which horizons? | Intraday and swing for both markets, plus long-term Indian cash investing. FX carry requires a financing model. |
| Which orders? | Historical replay, shadow simulation and forward paper accounts first. Broker practice and real orders have independent release gates in Phase 10. |
| How much autonomy? | The agent may propose, test, rank and abstain. Deterministic controls own account authority, cash, loss limits, sizing, expiry and protection. Automatic promotion is initially restricted to eligible paper strategies. |
| What happens without internet? | Continue local monitoring, reports and offline research. Flag unknown positions and stale prices. Disable affected entries until feed and account state reconcile. |

These are implementation defaults for review. Keep capital, risk, loss, notification and automation settings explicit per profile. Never infer operator consent from a saved credential or a running terminal.

## 2. Starting point and practical constraints

The observations below describe one local inspection. Recheck them before implementation. A process can be running with expired credentials or missing quotes.

| Local evidence | Consequence for the build |
|---|---|
| Windows 11 Pro, i7-9700K with eight cores, 32 GB RAM, RTX 5070 with 12 GB VRAM | Use one Python service with bounded background work. Keep risk and execution independent of GPU inference. Benchmark before buying hardware. |
| Approximately 15.5 GB RAM and 9 GB VRAM free at inspection | Start with one local model at a time. Limit training concurrency when charts, PostgreSQL and MT5 are active. |
| Approximately 66 GB free on C, 882 GB on D and 256 GB on K | Keep existing locations intact. Budget new caches and model files on D after checking WSL growth. Keep an independently restorable backup outside the active machine. |
| Python 3.13, Node 24, FastAPI, React, PostgreSQL through WSL, Parquet, NumPy, Polars and PyArrow | Extend the existing stack. Use PostgreSQL for durable operational state and Parquet for sealed history. Preserve SQLite fixtures and portable restore support. |
| API, UI, PostgreSQL and MT5 processes observed. Kite login details saved with Windows, no active Kite session. OANDA practice unconfigured | Provide guided reauthentication. Verify live permissions and fresh quotes separately. Use independent venue health so an India outage does not block unrelated FX observation. |
| Recording schedule, recovery, scheduled paper template, automatic backups and NSE/BSE research jobs were off | Add an explicit operating profile. Prevent duplicate starts when the new supervisor and old schedules coexist. Keep operator controls and existing backups. |
| Hourly Midnight research task present. Its last successful process exit still left provider publications pending | Track job completion separately from data completeness. Keep retry state and show the last usable session by feed. |
| Four archived FX pairs over two example market days yielded 1,022,473 quotes and five intervals longer than 30 seconds | The local read and candle calculation was fast. The sample did not test continual execution, PostgreSQL writes or model inference. Use the gaps as regression cases. |
| Five ready versions in the inspected catalog were schema 3 Midnight definitions. The generic forward adapter requires schema 2 | Build an adapter with timing and replay parity tests. A ready label alone cannot grant forward eligibility. |
| Midnight records contained 15,503 observations, 3,688 distinct event keys and just 42 distinct keys with a closed outcome | Group duplicate observations. Begin with deterministic rules and abstention. Insufficient evidence must block promotion. |
| Three NSE and three BSE daily series were saved. Two BSE series had only 21 bars. No Indian minute records, company facts, cash rules or forward accounts were found in the active tables | Begin Indian data acquisition immediately. Treat archived fixtures and examples separately from usable production coverage. |
| No configured local model. The inspected project environment lacked Optuna, CatBoost, LightGBM and scikit-learn | Start with the existing research engine. Add a pinned, isolated inference or training environment only after replay and data checks pass. |

The [five-year CRT comparison](research/hw-strategies/phase23-costs.md) shows sparse outcomes. The [New York reversal study](research/hw-strategies/ny-reversal.md) shows that greater trade frequency can come with worse returns. Use both as regression cases. Daily wins are a configurable stopping objective. Neither daily wins nor a positive daily balance can be guaranteed.

## 3. Service design

### Three independent clocks

| Clock | Drives | Survives |
|---|---|---|
| Service uptime | Supervision, health, durable queues, notifications, backups and restarts | Browser closure, market closure and recording rotation |
| Market session | Eligibility, warm-up, new entries, close windows, daily counters and reconciliation | An already-running service crossing midnight and a late application start |
| Strategy horizon | Signal cutoffs, expiry, holding period, outcome maturity and learning schedule | Session changes for swing and investment positions |

Persist UTC instants, source timestamps, receipt times and the calendar revision. Display IST by default. Use exchange calendars for Indian cash, including breaks, holidays and special sessions. Use each FX provider's schedule and a configured trading-day boundary, with timezone and daylight-saving tests. Use a stable session ID derived from the calendar, venue and trading date. Starting a new process, rotating a file or refreshing a login cannot reset risk or win counters.

### Runtime flow

```text
Windows startup or logon
  -> supervisor -> database + profile checks -> reconcile -> per-venue readiness
MT5 / Indian feed -> normalized observations -> durable event log -> bar and feature cache
  -> compatible strategy evaluators -> grouped proposals -> agent selection or wait
  -> transactional risk reservation -> paper execution -> fills and portfolio ledger
  -> chart events + notification outbox + journal + reconciled reports
Sealed observations and decisions -> shadow replay -> validation -> version registry
  -> next eligible session loads a pinned policy
```

The application stays local and single-user. Reuse the API lifecycle in [main.py](../research_backend/app/main.py). Give each feed and account a single owner with an expiring lease and generation number. Evaluate independent strategies concurrently against an immutable snapshot. Sort results by evidence cutoff, policy priority and stable ID before any risk reservation. Keep a single transactional writer for each capital pool. A slow research task cannot block protective exits.

### What happens in real operating conditions

| Condition | Required behavior |
|---|---|
| Started mid-session | First reconcile exposure and locks. Restore prior evidence and load permitted history for warm-up. Permit new decisions only after fresh quotes and completed prerequisites. Earlier signals remain retrospective. |
| Indian session ends while FX remains open | Stop Indian intraday entries, manage exits using the configured cutoff, reconcile and publish the Indian report. Continue FX, swing monitoring and scheduled work. |
| All markets closed | Wait for the next calendar event. Run due research, maintenance and backups. Suppress expected closed-market staleness alarms. |
| A recording reaches its file limit | Seal the segment and continue from the exact next cursor. Preserve open positions, pending orders, features, subscriptions, risk counters and evidence links. |
| One feed loses authentication or a peer is missing | Block affected entries, continue monitoring exposure and alert the operator. An alternate chart price cannot authorize a fill. |
| Backend, WSL, power or network interruption | Detect downtime on restart, preserve the gap, renew ownership and reconcile before new entries. Never infer an executable price during downtime. |
| Browser closes | Keep all backend work active. Persist events for later viewing. External alerts work only with a configured server-side channel. |
| Operator pauses or stops | Pause rejects new entries and retains protection. Emergency stop cancels pending entries and follows the configured exit policy. A shutdown persists exposure and outstanding work. Restart respects every manual lock. |

## 4. Delivery sequence

Each phase ends in a demonstrable capability. Work may start on independent data, UI and research tasks as indicated in the [backlog](MULTI_MARKET_BACKLOG.csv). Paper execution remains disabled for any unsupported combination of venue, feed, strategy and account.

**Journal work in every phase** · Start the method inventory during Phase 0. Add a versioned teaching example and an explanation link to every new decision type. Phase 4 delivers the common chart player, Phase 5 connects all strategy families, Phase 6 adds financial statement and holdings demonstrations, and Phases 7–8 explain agent selection and changes. Phase 9 checks the entire catalog for missing content.

### Phase 0 · Establish a recoverable baseline

**Deliverable** · A reproducible readiness report and isolated test profile.

- Record the exact commit, working-tree differences, dependencies, machine resources, active database binding, schema, installed tasks, data dates and permissions. Only report presence and status for credentials.
- Inventory both the general forward engine and the Indian cash engine. Map their order, exposure, recovery and calendar semantics. Freeze representative old and new strategy versions as test fixtures.
- Follow the [PostgreSQL runbook](postgresql.md). Back up both logical stores, Parquet manifests, journal, paper receipts and model metadata. Restore into a separate profile with schedules and broker calls disabled. Test the previous application version against its matching snapshot.
- Start building an Indian coverage report and acquisition queue immediately. Record the provider, permitted use, venue, ISIN, timeframe, missing dates, first and last available timestamps and publication delay.

**Exit test** · A clean process reproduces sample balances, hashes, selected strategy decisions and data counts from the restore. No production order, schedule or credential changes occur.

### Phase 1 · Keep the service running independently of the UI

**Deliverable** · A supervised Windows backend that can remain active across arbitrary numbers of sessions.

- Add an opt-in Windows launcher and watchdog. Respect interactive Windows user scope for DPAPI and MT5. Verify database readiness, single-instance ownership and API health before enabling jobs. Start headless research when possible and clearly report any interactive dependency.
- Separate service state from per-venue state. Use STARTING, RECONCILING, WARMING, READY, DEGRADED, CLOSED and STOPPED. Persist transitions, reasons and next retry. Store the desired enabled state independently from temporary health.
- Replace dependence on a single UTC start minute with durable due jobs, missed-run handling and independent venue calendars. A missed research job can catch up. A missed trading action cannot be submitted retrospectively.
- Keep existing manual controls. Add a migration screen for [Operations](OPERATIONS.md), the legacy recorder schedule, India routines and the hourly Midnight job. Give each job one owner. Deduplicate by job, profile, market, session and version.
- Add first-line notices for service start, failure, recovery, operator action and required login. Add queue depth, lag, RAM, disk space, data age and heartbeat to health checks.

**Exit test** · Exercise duplicate launch, browser closure, process crash, WSL unavailable, late start, market holiday, overnight and weekend transitions. One active owner survives. A manually paused profile stays paused. No user needs to restart a recording every day.

### Phase 2 · Continuous four-symbol data and market calendars

**Deliverable** · A common market-data interface with recoverable recording segments and independent venue scheduling.

- Introduce a versioned instrument record with stable ID, venue, ISIN or provider symbol, currency, tick size, quantity step, price scale, trading calendar, settlement rules and supported order types. Keep NSE and BSE listings distinguishable and link the underlying issuer for exposure checks.
- Extend [quote_recording.py](../research_backend/app/quote_recording.py), [recording_hub.py](../research_backend/app/recording_hub.py), [markets/capture.py](../research_backend/app/markets/capture.py) and the connected desk's single-active-recording constraint. Scope leases to the provider connection and venue. Multiplex symbols where supported. Test concurrent MT5, NSE and BSE subscriptions.
- Keep bounded physical files and add a logical stream spanning them. Persist source identity, start and end cursors, predecessor digest, receipt order, watermarks and gap events. Audit every 480-minute assumption in review, watches, risk, schedule controls and API schemas. No forced session exit at a segment boundary.
- Retain a short overlap on recovery. Deduplicate by source identity and provider sequence or the existing occurrence-aware tick key. Preserve distinct equal-price ticks. Late data can correct history with a revision and cannot change a published decision.
- Derive shared bars incrementally with closed-bar and peer-readiness flags. Keep enough history for each strategy's largest lookback. Backfill only from compatible sources and tag availability. Quarantine ambiguous timestamps and crossed prices.
- Separate transport health, market status, per-symbol freshness and suitability for execution. Preserve the existing conservative stale-price protection until a replacement passes equivalent tests. Apply independent scope only where the portfolio can still be valued safely.
- Verify NSE and BSE calendars for each supported year. Use the [provider routing rules](market-data-priority.md) to distinguish research fallback from executable data. A changed feed needs a new binding and explicit reconciliation.

**Exit test** · Replay at least three successive segment boundaries with positions and pending orders open. Compare with an unsegmented reference. Demonstrate four FX symbols and a mixed portfolio including both Indian venues, with one provider offline. Prove zero duplicate fills, zero silently missing ranges and no reset of session state.

### Phase 3 · Unified paper trading, risk and daily goals

**Deliverable** · A first end-to-end paper session with one verified strategy per market, shared controls and independent books.

- Create a schema 2 FX baseline and a versioned Indian cash baseline in the isolated profile. Use one simple rule per market to prove the full path before adapting all families in Phase 5. Save fixed inputs and expected results for every later comparison.
- Add an account and portfolio layer over the existing [Forex forward engine](../research_backend/app/forward_engine.py) and [Indian paper engine](../research_backend/app/markets/forward.py). Reuse their execution models. Keep replay, shadow, paper, practice and live balances isolated.
- Remove fixed two-pair assumptions from the new FX execution path in strategy definitions, portfolio risk, recorder binding, forward store and selectors. Validate price precision, units, pip values and account conversions per instrument. Preserve old receipts and pinned semantics.
- For India, replace the unconditional once-used symbol behavior in the new policy with a session counter and explicit retry rules. Keep whole-share sizing, depth limits, cost schedules, capital availability, venue identity and holiday checks.
- Model planned and effective R:R separately. Compute effective reward and risk at executable bid/ask with estimated commissions, slippage and other applicable costs, without double-counting spread. Reject zero risk, invalid stop direction, poor reward, missing conversion or unaffordable quantity. Recheck at submission and simulated fill.
- Reserve capital and downside atomically. Enforce per-order, per-symbol, currency, sector, issuer, correlated exposure, daily loss, drawdown, position-count and total-budget limits. If a shared limit cannot be valued, block new risk against that limit.
- One pending entry or open intraday episode per instrument by default. Tie compatible proposals to one decision. Reject duplicates and conflicting entries with reasons. Protective checks, cancellation, reduction, time exits and emergency handling always take priority over new signals.
- Define entry cutoff, expiry and closing policy per market and strategy. Peer-only instruments never trade without an active slot. A halt with no executable price leaves exposure visibly unresolved and blocks unsafe reopening.

**Daily goal rule** · Default to one profitable completed intraday episode per instrument per market session. Follow the [trade identity policy](TRADE_IDENTITY_POLICY.md). Sum realized cash flows and allocated costs through the final close. A positive net result increments wins once. A breakeven or partial close cannot increment wins. Record target hits separately from profitable time exits. Losses still count toward attempts and risk limits. A win after an earlier loss can leave daily P&L negative.

Persist the lock across restarts, strategy changes, file rotation and removal from the watchlist. Prevent bypass through an alternate listing of the same underlying if the issuer lock is enabled. Reset only at the next eligible session after reconciliation. Continue shadow observation. Never increase risk to chase a win.

**Exit test** · Replay loss → partial exit → profitable final close → duplicate close → additional qualified signal → restart → next session. Verify exact net, attempt count, one win, one suppression, persistent lock and correct reset. Repeat with simultaneous proposals and insufficient cash. Reconcile each ledger independently.

### Phase 4 · Show every decision on charts and deliver notifications

**Deliverable** · One live dashboard for the four slots plus separate views for watchlists, holdings, system health and learning.

- Extend the React terminal, Forward Desk, India workspace and existing inbox. Each tile shows market, source, quote age, strategy, decision stage, planned and effective R:R, open risk, realized and unrealized P&L, attempts, wins and lock reason. Always label execution mode.
- Stream ordered events to the UI with a resume cursor and a snapshot fallback. Draw the original setup, zones, peer evidence, entry, proposed and filled prices, stop revisions, partial reductions, target and final exit. Use a separate toggle for shadow alternatives. A click opens the contemporaneous evidence and bounded replay.
- Persist each transition and its delivery request in the same transaction. Use an outbox with channel-specific deduplication IDs, retries, rate limits, redaction and visible failed delivery. Offer inbox, desktop and optional opt-in server-side mobile delivery such as Telegram. Keep tokens in an OS-protected store. Send a test message only after the channel is explicitly enabled.
- Allow per-stage, per-symbol and severity preferences. Record every transition. Group repeated informational notices while keeping critical events individually visible. A channel failure cannot interrupt position management.

| Notification family | Events to expose |
|---|---|
| Service and data | Started, ready, warm-up, market open or closed, stale, login required, outage, recovery, low space, backup failure |
| Decision | Setup found, filter passed or rejected, confirmation, waiting, expiry, conflict, selected, risk refused, no trade |
| Position | Entry pending, fill, partial, protection changed, exit, cancellation, unresolved, win lock, loss lock, emergency action |
| Investing | Filing available, thesis changed, allocation drift, corporate action, review due, rebalance proposed or filled |
| Learning | Missed opportunity resolved, report ready, candidate tested, insufficient evidence, promoted, rolled back |

**Exit test** · Disconnect the UI and notification endpoint during a fill and restart the service. Reopening restores the chart once per event and shows whether delivery succeeded. Verify that later outcomes disappear when replay is rewound. Test four tiles on the target monitor, keyboard access and narrow-screen controls.

### Phase 5 · Make every available strategy discoverable and testable

**Deliverable** · A strategy registry and compatibility matrix that explain exactly what can run for each market.

Each registered version declares market, horizon, data requirements, price basis, calendar, warm-up, timeframe dependencies, peer instruments, decision time, entry, invalidation, expiry, management, cost model, resource budget and execution eligibility. Record the definition and code digest. Use explicit states such as research only, replay verified, shadow, paper eligible, suspended and retired.

| Family | Implementation and parity check |
|---|---|
| Saved strategy schema 2 | Adapt [strategy automation](STRATEGY_AUTOMATION.md) and [forward testing](FORWARD_TESTING.md). Match existing qualification time, rejection reasons and executable next-tick rules. |
| Midnight schema 3 | Wrap the five saved variants using their native cutoff, pinned data, timezones and calendar rules. Preserve original rejection and no-fill outcomes. Verify the dedicated live monitor independently. |
| Three-Candle CRT | Port phase rules from historical runs incrementally. Compare phase 1–3, session and combined studies, Phase 7 and configurable NY reversal against pinned fixtures. An intrabar rule must use an observed intrabar event. |
| SMT, FVG, order blocks, liquidity, MSS, CISD, London and session filters | Register reusable features or confirmations. Require a compatible entry and exit definition before a feature can form a trade. Enforce the order in which evidence became available. |
| Indian intraday | Start with opening range, trend and VWAP. Add volume, peer, structure and invalidation conditions from the existing cash evaluator. Test special sessions and partial days. |
| Daily and swing | Adapt SMA and breakout baselines with next-eligible-price execution. Add multi-day exit and financing rules from Phase 6. |

Build a dependency graph so identical features compute once per symbol, provider, timeframe, cutoff and version. Evaluate every enabled compatible strategy independently. Distinguish missing inputs, warm-up, rejection, timeout and unavailable logic from no setup. When a required comparison misses its deadline, abstain and record the omission. Bound outstanding work and stop admitting research before dropping live risk events.

**Exit test** · Every catalog entry has a tested capability or a visible reason for exclusion. For each eligible family, historical and streamed replay agree on identical known-at inputs. A delayed or missing peer cannot leak future evidence. Duplicate strategies and different worker completion orders yield the same final decision.

### Phase 6 · Build persistent swing and investment portfolios

**Deliverable** · A multi-session book with cash, holdings, investment research, proposed changes and attributable returns.

1. **Acquire evidence.** Pilot the existing Indian symbols first. Expand to a dated, liquid equity universe and then a broader configurable universe as coverage permits. Store listing histories, membership changes, delistings, sectors, original filings, revisions, publication times, ingestion times and source links. Show missing evidence explicitly. Require valid licensing and provider access before acquisition.
2. **Establish a portfolio ledger.** Track cash by currency, reserved and unsettled amounts, lots, average cost, fees, realized and unrealized P&L, dividends, splits, bonuses, rights, mergers, symbol changes and reconciliation exceptions. Apply each action exactly once. Keep raw execution prices separate from adjusted research prices. Reconcile cash and holdings after every import and restart.
3. **Add swing policies.** Support daily and weekly signals, next-session fills, gaps through stops, time exits, event risk, trailing protection and planned reviews. Test overnight FX financing and currency conversion first. Disable unsupported carry. Keep intraday and swing positions distinct even when the broker nets them.
4. **Add investment research.** Compute comparable growth, cash flow, debt, profitability and valuation from dated financials. Track sector comparisons, governance evidence, thesis, disconfirming evidence and review dates. A local model may extract cited facts. Validate units, reporting period, consolidation scope and arithmetic independently. Missing values remain unknown.
5. **Generate portfolio proposals.** Compare hold, add, reduce, exit and no action against cash, diversification, issuer, sector, turnover and concentration limits. Use explicit target weights and a rebalance threshold. Show costs, evidence and projected exposures before paper execution. Preserve a decision journal and require a verified eligible price.
6. **Measure results by horizon.** Compare intraday net expectancy and drawdown, swing gap and carry outcomes, and investment total return, cash flows, turnover, drawdown and a dated benchmark in the same currency. Keep deposits separate from investment gains. A daily win counter never scores an investment.

**Exit test** · Replay a portfolio through a holiday, restart, split, dividend, repeated action import, revised filing, delisting and partial sale. Verify exact quantities and cash, correct eligibility dates, no dividend double count, no access to a later revision and no forced sale at an intraday cutoff.

### Phase 7 · Introduce intelligent strategy selection and local AI

**Deliverable** · An agent that chooses instruments, strategy combinations and no-trade outcomes from validated choices. It explains each decision with stored evidence.

#### Decision sequence

1. Screen the eligible universe using data available at the decision cutoff. Rank quality and liquidity first. Keep existing exposure under management. Only replace a flat active slot after its configured review interval. Preserve lock history.
2. Classify context by venue, horizon, session, trend, volatility, spread, activity, peer readiness and upcoming known events. Return unknown when context is insufficient.
3. Generate candidates from a constrained sequence of setup, confirmation, trigger, entry, invalidation, exit and management rules. Reject incompatible timeframes, missing inputs, contradictory directions and duplicate definitions before testing. Keep a fixed baseline, single components, previously validated combinations and a no-action choice.
4. In offline research, cap search trials and compute time per family. Compare additions against the same baseline with one component removed. Record all attempted variants. Never generate and execute a new rule on the same observed opportunity.
5. At runtime, evaluate all compatible approved versions. Group correlated proposals by common event, instrument and exposure. Rank by out-of-sample net expectancy after costs, uncertainty, drawdown, turnover and portfolio fit. Require adequate evidence and a minimum advantage over no action. Resolve ties deterministically. Abstain on unresolved conflict.
6. Pass only a typed proposal to the independent risk service. Store candidate scores, rejected alternatives, evidence references, model and policy versions and final outcome. Generate the explanation from this record. Replay remains possible without an LLM.

For example, the FX agent could compare CRT alone with CRT plus an earlier SMT confirmation and an FVG retest. The India agent could compare VWAP reclaim with and without a volume filter. The investment agent could compare a quality screen to the same screen with valuation and sector constraints. These hypotheses require separate evidence by horizon and market.

#### Local compute plan

| Work | Starting allocation | Degradation behavior |
|---|---|---|
| Feed, risk, execution and UI events | Dedicated priority queues. Start with two bounded CPU evaluation workers and measure lag | Defer scans and research first. Block new entries if the required decision becomes stale. |
| Historical search | Polars and Parquet in bounded batches. Start with one background worker during open sessions and up to three when queues are idle | Pause on memory, disk, thermal or latency pressure. Resume from a trial checkpoint. |
| Statistical selection | Start with transparent baselines. Compare one tree-based ranker only when enough independent examples exist. Add Optuna only if bounded search improves validation efficiency | Pin the last approved model. If its inputs or runtime fail, use an explicitly tested fallback or abstain. |
| Local reasoning | Benchmark one quantized 7–8B model on the RTX 5070 using a loopback runtime. Measure peak RAM, VRAM, latency and schema accuracy before enabling it | Queue summaries and use deterministic explanations if unavailable. Keep the GPU outside the price and order path. |

Use the existing [local reviewer](../research_backend/app/markets/review.py) as a starting point. Treat financial documents, news and model output as untrusted data. Restrict extraction to a schema, source passage and as-of date. Keep credentials, shell commands, arbitrary code, risk edits and broker tools outside the model interface. Add a malicious-document test and a disconnected-model test.

**Exit test** · Replaying a snapshot with shuffled worker completion order yields the same validated decision. A fabricated feature, unknown symbol, stale score, excessive exposure or altered model digest fails closed. Compare the agent against fixed rules on unseen periods. If it adds no measured benefit, keep it in shadow.

### Phase 8 · Learn from wins, losses and missed opportunities

**Deliverable** · A repeatable review cycle with evidence-backed strategy changes, next-session selection and rollback.

| Observation | What to store and test |
|---|---|
| Executed winner or loss | Entry assumptions, actual fill, realized costs, excursions, management, outcome and whether failure came from signal, sizing, execution or data |
| Valid signal blocked by an existing position, risk or daily lock | Exact blocking rule and simulated alternative. Keep hard safety limits fixed. |
| Rejected setup, expired order or missed fill | Counterfactual outcome under a predeclared entry and expiry rule. Distinguish an avoided loss from a missed winner. |
| Missed setup found after the fact | Mark retrospective discovery. Freeze it as a hypothesis for future testing. Exclude hindsight labels from contemporaneous decisions. |
| Missing quotes, uncertain ordering, unresolved holding | Mark unknown or pending. Exclude from supervised labels until resolved. Publish counts and reasons. |

#### Review and promotion cycle

- At each venue close or review boundary, freeze the event set and reconcile actual ledgers. Simulate alternatives in separate books using only later eligible quotes, original spreads, latency and costs. Compare portfolio-level alternatives under the same capital limits. Do not add overlapping hypothetical profits.
- Store a parent event key across feeds, repeated rules, nearby variants and retries. Group by originating opportunity and keep related rows together in chronological splits. Purge overlapping outcome windows and embargo unresolved horizons. Use data known at the time, including publication delays and the historical stock universe.
- Use rolling development windows, walk-forward validation and a final untouched holdout. Freeze metrics, minimum sample, trial budget, uncertainty method and stress scenarios before opening the holdout. Correct for multiple searches. Record negative results. A reused holdout becomes development data.
- Compare against the active version, a simple baseline and no action. Evaluate net returns, drawdown, worst day, turnover, stability by period, concentration, tail losses, no-trade frequency, unresolved rate and cost sensitivity. Use horizon-appropriate benchmarks for investments.
- Run challengers in shadow. Publish a reasoned verdict, including insufficient data. Candidate changes stay inside an approved parameter range and cannot loosen safety policy. Review new rule families and model changes separately.
- Stage a passed version atomically at the next eligible boundary. Keep open positions on their original management rules. Save the previous version and a one-action rollback. A failed or late job leaves the current version unchanged. Detect drift and suspend new use of a failing policy without abandoning its open positions.

**Initial paper promotion policy** · Proposed minimum for an intraday challenger is 100 independent resolved opportunities across at least 30 distinct sessions, three chronological validation windows and 20 eligible shadow sessions. Require a positive lower 95% confidence bound on paired net improvement after costs using time-block resampling with a predeclared multiple-testing adjustment, no material breach of the approved drawdown budget, and no unexplained ledger or safety errors. Sparse or dependent evidence can require substantially more data. These are starting research gates, not proof of an edge. Keep swing and investing on manual promotion until their own outcome horizons, sample requirements and benchmarks are validated.

**Exit test** · Deliberately introduce look-ahead, repeated rows, a late filing, an unresolved trade and a candidate that wins only before costs. Each fails the corresponding check. A known valid fixture can be staged, applied once at the next session and rolled back after a restart. A no-change report is a successful learning run.

### Phase 9 · Qualify continuous operation

**Deliverable** · A reproducible release report with a separate result for each venue, strategy family, horizon and deployment mode. Passing a soak test qualifies the tested build and load. The running service has no soak-test deadline.

| Test | Proposed pass condition |
|---|---|
| Accelerated multi-week replay | Cross at least one weekend, holiday, special session and FX daylight-saving boundary. Include a missing calendar, mixed venues, segment changes, overlapping signals and late startup. All session resets and locks match expected IDs. |
| 72-hour continuous local test | Keep four active slots, strategy evaluation, chart clients, notifications and research running against controlled feeds. Execute repeated browser reconnects and forced restarts. No duplicate orders, missing event sequences without a recorded gap, orphan risk reservations or unexplained balance changes. |
| Latency and resource test | Measure p50, p95 and p99 by stage with and without local AI. Initial targets are p95 under two seconds from an eligible committed bar to a decision and under three seconds from publication to a visible chart mark. Track source-to-receipt latency separately. Set a tighter separate budget for any intrabar strategy before eligibility. |
| Failure tests | Inject database restart, disk pressure, auth expiry, dropped transport, stale peer, bad clock, failed model, duplicate worker and lost notification acknowledgement. Require explicit degraded status, protected exposure and deterministic recovery. |
| Forward observation | Target 20 eligible sessions per intended market with provider access. Include overlapping FX and India hours and time with the UI closed. Compare captured evidence, decisions, fills and alerts daily. Record inactive days and untested scenarios. This is an operational check, independent of statistical promotion. |
| Recovery and education | Restore a fresh profile, verify every ledger and current lock, reopen saved decisions and their original lessons. Confirm automatic jobs remain opt-in on the restored copy. Every shipped method passes the Journal coverage checks. |

Record host resources, build SHA, configuration digest, input hashes, provider coverage, test commands, failure traces and exclusions. Mark each check passed, failed or blocked. Use the [local verification runner](LOCAL_VERIFICATION.md) with disposable storage for automated tests. Keep real-feed qualification separately authorized and read-only.

Extend [the current eight-hour simulation](../tests/test_ops_soak.py), [forward tests](../research_backend/tests/test_forward.py), [Indian paper regressions](../research_backend/tests/test_india_paper_regressions.py), [daily research tests](../research_backend/tests/test_daily_workspace.py) and [market workspace browser tests](../frontend/e2e/market-workspaces.spec.ts). Add a PostgreSQL integration run alongside SQLite tests. Measure queue size and retained memory after warm-up. Set bounded retention and an alert before disk exhaustion.

**Exit test** · The operator can start, observe, pause, resume, recover, reconcile and restore without editing the database. Outstanding incidents block only the capabilities whose safety or evidence is unresolved.

### Phase 10 · Qualify broker practice and real execution separately

**Deliverable** · A per-provider readiness decision and, only after explicit approval, a tightly limited execution pilot.

1. Keep current Kite read-only behavior and existing broker guards intact throughout the earlier phases. Check current broker documentation, account eligibility, permitted products, venue rules, applicable legal and regulatory requirements and data permissions for the operator's jurisdiction. Record sources and dates. Treat real FX access and Indian cash access as separate decisions.
2. Use a separate execution adapter, credential scope, account allowlist, mode banner and explicit arm state. Implement client order identity, asynchronous acknowledgement, amend/cancel, partial fills, order rejection, protective orders, position snapshots and broker reconciliation. An uncertain submission is reconciled before any retry.
3. Qualify each adapter with a simulator and an available authorized practice environment. Test connection loss during submission and when exposed. Verify which protections remain at the broker if the PC goes offline. Exclude unsupported workflows.
4. Require explicit approval for each live account, product, risk budget and pilot. Start with supervised confirmation and the smallest approved exposure. Test independent emergency access and daily statement reconciliation. Keep unattended execution and live strategy changes disabled until separately evaluated and approved.
5. Stop new entries on mismatch, risk breach, ambiguous ownership or exhausted limits. Reconcile outstanding exposure through the broker. Roll back to observation mode. Never restore a database snapshot as a substitute for reversing a broker transaction.

**Exit test** · Every submitted intent reconciles to a broker state and each execution to cash and holdings. Document remaining limitations and an independent stop procedure. An unsupported provider stays read-only even if another venue qualifies.

## 5. Engineering handoff

### Proposed records and interfaces

Extend existing records where possible. Keep original evidence immutable. Add versioned migrations with the PostgreSQL migration role and matching disposable SQLite schema changes. Test old export, backup and replay formats before cutover.

| Record group | Essential fields and invariant |
|---|---|
| Profile, instrument, session, service lease | Profile revision, desired state, account mode, instrument identity, calendar version, session key, owner generation and heartbeat. One active owner per resource. |
| Stream segment and checkpoint | Feed, ordered source cursor, predecessor, receipt timestamp, cutoff, hashes, gap status and active feature state. Resume from a committed boundary. |
| Method, lesson, strategy version and policy | Stable ID, version, dependencies, implementation digest, applicability, prerequisites, demo reference, effective time, validation state and rollback pointer. |
| Decision and proposal | Event key, evidence cutoff, available-at timestamp, referenced inputs, alternatives, reason codes, model version, cost assumptions, lesson references and outcome horizon. |
| Reservation, order, execution, lot and exposure | Mode, book, instrument, currency, quantity, price scale, origin, idempotency key, fee allocation, position episode and reconciliation status. |
| Daily counter and restriction | Profile, risk group, instrument, session ID, target, attempts, net wins, realized loss, pending risk and persistent lock. |
| Outcome, trial and promotion | Parent event, actual or hypothetical origin, maturity, dataset digest, trial count, metric definition, holdout ID, approval and effective session. |
| Event outbox and journal | Immutable event sequence, channel, deduplication key, delivery state, linked chart range, method version, note revisions and learner progress. |

Use the existing loopback research API and add operator authorization for privileged controls. Proposed route groups under `/research/api` are `/runtime`, `/streams`, `/decisions`, `/books`, `/learning/methods` and `/experiments`. Reads return versioned snapshots and cursors. Commands require the expected revision, operator scope and idempotency key. Keep all broker commands outside the educational and model interfaces. Benchmark native PostgreSQL queries on high-volume paths before relying on legacy snapshot reads.

### First implementation batch

1. **P0-01** · Capture the actual checkout and current database profile, inventory in-progress CRT forward work and verify a disconnected restore. Reuse any completed prospective receipts as evidence. A completed-day receipt cannot stand in for a live fill.
2. **P0-02 and J-01** · Produce the data gap report and the method-to-lesson inventory. Seed one FX case, one Indian cash case and one investment case from the [Journal specification](LEARNING_JOURNAL_IMPLEMENTATION.md).
3. **P1-01 and P1-02** · Build single ownership, startup recovery and durable venue clocks with fake time first. Demonstrate mid-session startup, closed-market waiting and restart with an existing lock.
4. **P1-03, first user demo** · From a clean practice profile, start the backend, close the browser, pass a simulated trading-day boundary, reopen and inspect the uninterrupted event timeline. Select a recorded wait event and read its reason. The full guided chart player follows in J-03.

Keep the existing operator paths available behind separate feature switches while migrating. Deploy new workers first in observation mode. On rollback disable new entry creation, reconcile open work, preserve the evidence and return ownership explicitly. Never let old and new schedulers process the same account together.
