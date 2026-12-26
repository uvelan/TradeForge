# India paper desk

Open Agents → Live AI inside India. The exchange selector changes both the trained model and the listing keys. Live paper is the default. Replay has its own dated records and never seeds live trades or cash. The comparison studies lost money in the held-out audit. They remain research candidates with no order authority.

## Model migration

Use a new walk-forward results directory. Legacy text models require offline retraining from their pinned inputs. Keep reports and ledgers for historical review. Let existing paper positions close under their original bindings before switching models. Use a fresh paper profile for a new model identity. Never edit a ledger to force a match.

## Local worker

Use the same TradeForge storage profile, Windows user and Python environment as the research API, with the dependencies for [India training](INDIA_UPSTOX_TRAINING.md). Configure read-only market data access through India Settings. The standalone process reloads the saved Windows token on every pass. A browser or API session-only token is unavailable to it. Renew expired credentials through the provider and save them locally through Settings. Never include credentials in commands or logs.

From the checkout with these changes, point the last argument to the walk-forward results directory containing NSE and BSE report.json files and the respective final XGBoost `.ubj` artifacts. The artifact, features, exchange mapping, objective and model iteration count are verified before startup.

```powershell
python -B -m scripts.india_paper watch PATH_TO_WALK_RESULTS
```

The single-writer lock rejects a duplicate process. Closing the worker stops simulation. It does not place or cancel orders. Normal restarts reuse the exchange's state in the configured research market folder under india-paper. Daily rollover archives settled ledgers. A prior unresolved open trade requires review and blocks further entries. Do not discard state to resume. No automatic Windows startup is installed.

For a separate after-close check on the current exchange date run the following with the same profile.

```powershell
python -B -m scripts.india_paper replay-today PATH_TO_WALK_RESULTS
```

Replay follows the study's next-minute open to fifteenth-minute close convention. It omits spread and slippage. Missing executions are skipped. Replay is restricted to dates beyond the final audit and uses separate files. The live worker publishes the latest replay on its next pass.

## Feed and marks

Each exchange polls independently. The worker checks for an explicit 09:15–15:30 IST session. If the local calendar has no entry it requests that exchange's hours from the public Upstox market timings endpoint. Missing, split or shortened sessions cannot authorize simulation. Candle downloads run separately from quote updates and late results are discarded. A damaged state file pauses its exchange for investigation. A missing or incompatible replay is omitted from the dashboard.

The worker checks the provider exchange status and the TradeForge calendar. It fetches [Upstox intraday minute candles](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/) for cash listings, their sector indices and Nifty 50. The two models use their own score units, validation thresholds and exchange charge estimates. NSE uses a probability. BSE uses predicted net basis points. The BSE threshold can be negative.

The first eligible bar starts at 09:45 IST. Score every five minutes through the bar starting at 14:55 IST. The first 45 seconds after a bar closes are available for inference. Only the following minute can fill a signal. Require a fresh top of book, a subsequent market print and an observed quote newer than the decision. Simulate one share at the ask and use the bid for floating marks and time exits. The exit target is fifteen minutes after the signal bar closes. Unavailable marks show as unpriced. All P&L includes estimated round-trip charges. New signals skip held symbols and missed entry windows. Quotes are polled roughly every four seconds during normal sessions and less often when closed. No stale quote, completed-day replay or overnight backfill can generate a live entry.

## Dashboard access

The normal research API exposes GET /research/api/markets/agents/india-paper/{NSE|BSE}. It reads only explicitly marked simulation snapshots. If the existing API must keep recording Forex while these changes are being evaluated, the optional loopback adapter serves just the two India views.

```powershell
python -B -m uvicorn scripts.india_dashboard:app --host 127.0.0.1 --port 8477 --no-access-log
```

For that arrangement only, launch the frontend with TRADEFORGE_INDIA_PAPER_SIDECAR=1 in its environment. All other requests retain their original API destination. When the main API next starts from this checkout the adapter is unnecessary. The adapter and simulation process have no broker order endpoint.
