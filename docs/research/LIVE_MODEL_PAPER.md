# Live model paper testing

The diagnostic runner uses the saved Forex, Gold and Silver v6 models on read-only MetaQuotes-Demo ticks. Its ledger is separate from the rule-based paper monitor. It never submits orders, promotes models, changes calibration or updates the training archive. A failed validation remains a failure. See the [v6 review](MODEL_V6_REVIEW.md) for the reasons.

## Monitor in Agents

Open [Agents → Live AI](http://127.0.0.1:4180/?agentLive=1). Select an instrument to see its latest scanned bid and ask, all five chart combinations, confirmation levels and the reason for each decision. Select a row to keep watching that combination as new scans arrive. **Follow leading setup** returns to automatic selection. The shaded band marks the price area and the vertical line marks the scanned bid. A missing area means the agent has no confirmed level for that combination.

The view polls the local read-only `/research/api/markets/agents/live-ai` endpoint every five seconds. Quotes reflect the most recent successful minute scan. The runner heartbeat is separate. A heartbeat older than 45 seconds or a scan older than two minutes changes the status. **Pause display** affects only the view. Closing the tab leaves the background runner alone.

The history shows the latest 24 decisions across instruments, plus any earlier active orders. An approved setup can still expire before a paper fill. The original decision, later simulated fill and any exit are shown separately. A completed chart with no matching model signal has no score. Starting with `intraday-v2`, the ledger records the blocking filter, including an absent or opposite pattern, missing inputs, excessive costs, insufficient quote coverage or a closed entry window. Older decisions retain their original evidence.

## Run one session

Use the project virtual environment on Windows with the desktop MT5 demo terminal connected. The runner expects a completed v6 2R run, the local MetaQuotes demo archive from `scripts.ai_cross_feed` and the same storage profile used by the API. It verifies model checksums, symbol order, features and the prior feed. Recent completed days come from the demo terminal. Additional completed weeks are cached under `paper-diagnostics/prior`, separate from the frozen archive.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_live_paper
```

Open `storage/research/market/ai-data/paper-diagnostics/<UTC Monday>/paper.html` in a browser. It refreshes every ten seconds. The weekly `book.json` holds all scans, quotes and paper trades, including unpriced exits. Integer prices in the JSON use 100,000 units per price unit. The report converts them to prices.

The runner allows one writer at a time and reuses the same week's book after restart. The model run must stay pinned for that book. Entry windows end early enough for full holding periods before 19:55 UTC for metals and 20:45 UTC for currencies. The runner stops after the final exit observation window. To stop sooner from another shell, run the command below. It expires pending entries and marks open positions unpriced.

```powershell
.\.venv\Scripts\python.exe -m scripts.ai_live_paper --stop
```

## How the agent chooses charts and prices

Scans marked `intraday-v1` or `intraday-v2` evaluate five combinations per instrument every minute. They use M15 → M5 → M1, H1 → M15 → M1, H1 → M15 → M5, H4 → H1 → M5 and H4 → H1 → M15. The first chart establishes momentum, the second confirms structure and the third times entry. Each combination uses an existing v6 model pair. Earlier scans in the same book retain their original decisions.

1. Before the confirmation candle starts, require three complete higher candles. The net move must be at least half an average range with two bodies and the last close pointing the same way. A newer higher close can cancel that bias. Missing minutes invalidate the affected path.
2. The latest completed middle candle must agree with momentum. Identify a close beyond the previous four bars, a sweep and reclaim of the opposite extreme, or a three-candle fair value gap with directional displacement. Breaks and sweeps use a band of 15% of the preceding mean range on either side. Gaps use the actual edges.
3. Wait for a later closed entry candle to touch the area and close directionally back through its midpoint. A close beyond the far edge invalidates it. The first rejection is actionable only at its close. The next middle close replaces the setup. If areas overlap, use the nearest qualifying midpoint. If actionable paths disagree on direction, abstain.
4. Check the bid, ask and adverse slippage against the area before ranking and again at the first later fill tick. The price must stay on the confirmed side of the midpoint and within one area width beyond the near edge.
5. Only matching directions and trigger timeframes enter the existing cost and feature pipeline. The original study scored qualifying patterns with LightGBM. For new offline artifacts, scripts/boosting.py uses XGBoost CPU and a versioned UBJSON format. Preserve any historical LightGBM artifacts with their original environment. Version 2 applies prior-day corrections to every matching pattern before ranking and checks that the full hold fits the session before comparing tradeable horizons. When two paths share a winning pair and direction, prefer stronger normalized momentum. A missing model signal, insufficient score, stale quote or risk veto prevents entry. The prior archive, model cutoffs and rolling floor calculation are unchanged. See the [21 December audit](PAPER_AUDIT_2026-12-21.md).

Pattern detection and the safety checks are rules. The trained models estimate trade outcomes and rank admissible candidates. They have no new training labels for these three-chart combinations. This policy is a forward experiment and requires its own independent validation. The report shows one leading path per instrument and an expandable comparison of every path.

## Read the results

Scans use completed trigger and parent candles and the current minute's opening spread. The entire nine-symbol snapshot must have current-minute quotes no older than ten seconds at decision time. A missed scan never generates a retrospective fill. Model scores include prior-day adjustments and must clear the original calibration cutoff and rolling floor. First-day warm-up uses historical demo outcomes and excludes the current UTC day.

Each model may have one position at a time. A pending entry needs a subsequent tick within ten seconds and inside the cost limit. Long positions enter at ask and exit at bid. Shorts use the opposite sides. The simulation applies one adverse increment per fill, a 2R target, the selected fixed or protected exit, cooldowns and model-specific daily and weekly limits. Missing exit coverage blocks further entries for the day. A stop may fill worse than its level. Results use planned risk units, without cash sizing or broker execution.

A diagnostic order does not establish model eligibility. The static report shows each decision as originally recorded. The orders table shows subsequent fills and exits.

## Follow ongoing training

Use `python -m scripts.ai_live_paper --follow` from the virtual environment to continue on weekdays alongside [challenger retraining](MODEL_CHALLENGERS.md). This leaves an existing session running and checks for a new UTC day every 30 seconds while idle. A completed validation pass prevents a new session from starting. The active session follows its normal cutoff. The same `--stop` command stops both the session and the weekday loop. The paper process does not grant execution authority to any fitted model.
