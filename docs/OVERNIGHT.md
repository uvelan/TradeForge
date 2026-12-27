# Overnight V3 paper research

V3 is opt-in. It creates twelve separate paper ledgers using the same verified FX observations. The original [six-book comparison](FX_COMPARISON.md) keeps its own ledger and lock. The **Agents → Live AI** screen shows the overnight results separately when a valid V3 projection is available. The [implementation board](http://127.0.0.1:4396/) tracks development only.

## What each book tests

| Book | Additional decision after the native M1 gap rules |
|---|---|
| A | Baseline with no model veto |
| B | Trained v6 Forex filter |
| C | B and Gemma |
| D | B, Gemma and Bonsai |
| E | Gemma alone |
| F | Bonsai alone |
| G | Both language reviewers must approve. Weigh the three candles, wick and 15/60-minute moves for evidence supporting and opposing the proposed side. |
| H | Regularized logistic classifier with gap width, cost, impulse and follow-through |
| I | The same reviewers as D, with explicit validity checks and a strictly later observed quote. Use D as the timing control. |
| J | Reject when two holds are already in use, held risk reaches 150 basis points, pricing is missing or the setup spread exceeds 25 points. Native sizing still applies. |
| K | Use B on a confirmed trend and H on a potential reversal. Skip ambiguous regimes. |
| L | Require valid votes from all four reviewers. At least two must approve with at least two thirds of the total weight. |

Every book uses the existing risk, spread, retest, latency and protection rules. All model and policy decisions are vetoes. Only the paper engine can admit an existing setup. New policies expire at the end of the one-minute window and require a quote after approval. Unknown votes expire without admission. A–F retain the original comparison timing.

At the start of a new session, V3 replays receipts for settled prior UTC days. H needs at least 40 completed, distinct A examples. It reserves the last fifth chronologically and drops training labels unavailable at that boundary. Training requires at least 24 examples with both classes. A close is observable at the ledger receipt time. The five-candidate historical screen uses prior data only and never changes a policy. Reliability weights use the last reconciled session's B, E, F and H results with smoothing and an equal-weight fallback. The model and weights are frozen in the daily checkpoint. Until H is ready, H, the reversal path in K and L can decline every setup. Check the model status before comparing counts.

## Verify the Windows host clock

Run `python -B -m scripts.diagnose_mt5_time --clock-only` before a session and after a suspected time jump. This read-only check opens no terminal. It exits with code 1 if Windows Time is unavailable, the English status fields are unrecognized, the service reports a sync error or an invalid leap indicator or stratum, or the last good sync is over 2,048 seconds old. This age limit allows one missed poll on a workstation with a 1,024-second polling interval. It applies to this diagnostic only.

For an unmanaged desktop, have an administrator verify three reachable NTP peers in client mode and a poll interval appropriate for the observed drift. The tested profile uses three peers with flag `0x8` and both MinPollInterval and MaxPollInterval set to 10 (2¹⁰ seconds). Save existing settings before changes. Follow [Windows Time configuration guidance](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/windows-time-service-tools-and-settings) and respect managed policies. Check `w32tm /query /status /verbose` and compare offsets using `w32tm /stripchart /computer:time.windows.com /samples:5 /dataonly`. Defer large corrections until paper exposure has settled.

A forward adjustment can push quotes past the ten-second freshness limit. Correlate Windows System log Kernel-General event 1 with recorder publication times and STALE / UNRESOLVED receipts. Preserve the original times and protective exits. The shared window excludes trades opened before the trained books started, including earlier open positions with missing marks. Those positions still consume risk.

## Operate from the repository root

Use the project Python environment and the same storage profile as the local app. First confirm a running **paper** FX desk, a verified MetaQuotes demo terminal, the existing recorder, current instrument registry and stream, the local v6 model and both configured Ollama reviewers. The supported symbols are EURUSD, GBPUSD, AUDUSD and NZDUSD. Keep the desktop awake and connected. The supervisor does not start the terminal, configure credentials, resume the desk or install a service.

```powershell
python -B -m scripts.overnight status
python -B -m scripts.overnight watch
```

Run one supervisor in the foreground. For a single UTC session use `python -B -m scripts.ai_comparison --overnight` instead. To allow the supervisor to register an unchanged set on a subsequent weekday, start it with `watch --renew`. This **writes the shared observation registry**. Leave it off unless that is intended. A flat paper account, unchanged plan, matching declarations, demo checks, an available writer lock and a second check inside the registry transaction are required. A conflicting registry, prior unresolved exposure, missing recorder or stale data prevents new admissions. The desk must adopt the registered day before the child starts.

The supervisor writes a heartbeat during polling. It excludes duplicate supervisors, limits restarts to three per UTC day and waits across daily close and weekends. The configured end is 20:45 UTC. The supervisor begins draining by 20:44 UTC and the paper engine applies its own cutoff. A pause blocks admissions and preserves protection. A directly observed pause and resume can advance the control revision. Changed profile, plan, skipped control history, emergency, missing prices or reversed clock require inspection. Never clear a safety gate to make a test pass.

The supervisor checks the child writer, session and durable book progress. Its status display cannot authorize entries. If the session was supervised or a prior supervisor left an `admission.json` record, the single-session command reports `SUPERVISOR_REQUIRED` and only protects outstanding positions. Resume under the supervisor even if the record is from an earlier date. Keep the record intact. A new grant requires fresh progress and a reconciled protection cycle.

## Stop, verify and roll back

From another shell using the same environment run

```powershell
python -B -m scripts.overnight stop
python -B -m scripts.overnight status
```

The root stop request is persistent. Keep the recorder, desk and worker available for protective exits. Verify a fresh STOPPED result, zero pending and open positions in every book, and a reconciled brief. A stopped process or stale heartbeat alone cannot confirm flatness. If no worker remains with outstanding exposure, start the supervisor with the stop request still present to protect the oldest checkpoint. If the restart budget is exhausted, inspect the cause before starting a single protected worker. Preserve the registry and original quotes on RECONCILIATION_REQUIRED. A manual stop does not affect the original six books. Retain all data and leave the supervisor off to roll back. Only an operator should remove a root stop after confirming flatness and deciding to restart. A stopped day remains closed.

## Check current paper P&L

Run `python -B -m scripts.overnight pnl` in the same storage profile for all twelve books. This command replays the current checkpoint and reads verified recorder quotes. It also checks for older unresolved exposure before selecting today. Realized and floating results are in USD cents. Longs mark at bid, shorts at ask. Open results include booked fees and any reductions, excluding future exit costs. A missing or stale mark makes floating and total values null. The overnight table shows both values separately. The oldest open mark in each book must be no more than ten seconds old. A paused display, a lost connection or an unverified open mark shows Unpriced. Realized P&L and drawdown use completed episodes. No book is required to trade.

## Compare a pinned candidate

With the current overnight session monitoring a verified demo desk, launch a second process in the same storage profile. Pass the path to the approved local policy JSON and its separately recorded SHA-256.

```powershell
python -B -m scripts.overnight_pair $policyPath $approvedSha256
```

The policy pins the Forex run, cutoff for each of B/C/D/I, fitted H model and probability threshold, K movement limits, L weights and last calibration day. The file must identify a completed prior calibration and a diagnostic-only run without order authority. Keep the policy and market records local.

The candidate starts flat. It copies only control setups formed after launch and shares the original reviewer votes. The two groups poll independently. Full sessions includes earlier positions. Shared window compares trades opened since candidate launch, while earlier holdings and attempt budgets can still affect admissions. Expand a row to inspect full-session decision counts and individual trades. Missing or stale marks suppress affected totals.

Check `ai-data/fx-candidate/paired.json` for display data and the dated `book.json` for receipts. A separate writer lock protects candidate state. For a candidate-only drain, create `ai-data/fx-candidate/stop` and leave the worker and recorder running until settlement. A control stop also drains the candidate. Restart with the original policy. A worker that cannot verify admissions protects outstanding paper positions and exits once flat. This command covers one session.

The MT5 reader checks ten seconds of recent history during short polls. Late ticks retain their actual arrival times. Deploy a recorder restart only after both groups and the main desk have no positions, pending orders or unsettled entries. Changing the recorder generation during exposure can trigger protective exits.

## Read and export a session

Use the desired UTC day and a new output directory with an existing parent.

```powershell
python -B -m scripts.overnight report --day 2026-12-23
python -B -m scripts.overnight export --day 2026-12-23 --out .\overnight-review-20261223
```

The market storage directory contains `ai-data/fx-overnight/`. Inspect `supervisor.json`, `status.json` and `panel.json` for activity and `YYYY-MM-DD/book.json` for the authoritative checkpoint. The worker writes `morning.md` and `morning.json` on clean close. A manual interim report is provisional. Values are realized USD cents. Combined net sums alternative simulations and is unsuitable as a portfolio return. Missed winners and avoided losses compare closed A trades on the same pair and signal minute. Replaying recorded actions checks ledger consistency. It cannot establish broker fills, complete tick replay or future performance.

Export checks the settled ledger and writes `qlib_features.csv`, `trading_agents_evidence.jsonl`, `nautilus_quotes.csv` and a SHA-256 manifest. Respect label availability when importing. Quotes are samples without volume or complete tick history. These files require downstream adapters. V3 does not execute external frameworks, connect a broker, use Alpaca MCP or install crypto market makers. Keep the files local unless separately approved.

See the [delivery plan](implementation/overnight-v3/plan.md), [review findings](implementation/overnight-v3/audit.md) and [verification record](implementation/overnight-v3/verification.md).
