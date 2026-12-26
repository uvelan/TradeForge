# FX paper comparison

For the separate twelve-book experiment, see [Overnight V3](OVERNIGHT.md).

Current training writes XGBoost CPU 3.5.0 models as `model.ubj` and `exit.ubj`. Retrain in a fresh profile from the verified minute inventory. Keep old reports and text files as historical evidence only. The loader checks both heads against their hashes, roles and symbol order. Use only trusted local training output. The manifest and model must share a protected directory.

For FX, each minute is one ranking group. Linear-gain LambdaRank compares the first four ranked positions to lower positions and applies each setup's weight after group normalization. Early stopping uses NDCG at one. Refit calibration on the original chronological split before evaluating the held-out period. A new run ID must never take over open paper positions from a previous run.

Open **Agents → Live AI → FX paper comparison**. One worker reads each verified
MT5 observation once and advances six independent paper ledgers on that cut.
The ledgers start with the current desk configuration and separate counters.
They cannot write orders, charges, attempts or wins to the original desk.

| Book | Required approvals after the native M1 gap rules |
| --- | --- |
| A | None |
| B | Trained Forex v6 XGBoost filter |
| C | B plus local Gemma 3 4B |
| D | C plus local Bonsai 2 27B |
| E | Local Gemma 3 4B alone |
| F | Local Bonsai 2 27B alone |

All six use the same spread, retest, latency, first-quote, risk, cost and
protective-exit checks. The original desk's pause and emergency controls
also apply to the comparison. A model can veto a setup only. It cannot
choose an instrument, change the side or move an exit.

The v6 filter uses the M15/M1 FVG family, the recorded decision quote,
prior completed MT5 candles and the saved model cutoff. This is an experiment
using the raw trained score. The regular v6 scanner separately ranks multiple
strategies, adjusts for prior outcomes and uses different exits. Its eligibility
and the desk's qualification status are unchanged.

Reviewers see the same frozen setup. The two local models run sequentially on
loopback, off the quote and exit thread. Both can review a setup even after
a veto to measure disagreement. The table counts individual votes, including
model-side checks that reject inputs before scoring. Missing, invalid or late
votes cannot authorize a reservation. A passing book needs a fresh in-zone
quote after its last required approval, during the original one-minute window.
That means slower reviewers can miss a retest.

E and F each require only their own model's vote. They obtain the primary
pair's completed 15-minute and 60-minute moves independently of the model's
multi-pair feature checks. Gemma sees points relative to the trade direction.
Positive supports either side. A conflict requires an opposing move. Approval
requires two positive moves, a positive middle candle impulse and Gemma's
ALIGNED label. Gemma can still flag weak impulse or uncertainty. Missing
context and invalid responses block approval.

Expand **Recent rejections** for the latest 24 decisions. The checkpoint's
`reviews` keeps each setup, every model vote, evidence, latency and timestamp.
The individual books' `events` keep their vetoes, retest expirations and
execution failures. The evidence summarizes measured inputs alongside each
model's chosen label. Routine quote waits are omitted from the rejection list.
The panel shows one entry per model veto even if several books require it.

## Local operation

Use the project's virtual environment, the running FX paper desk with all four
pairs, a connected MetaQuotes-Demo terminal, a completed prior v6 run and
local Ollama with `gemma3:4b` and `bonsai-2:27b`. No cloud fallback is used.

- `python -B -m scripts.ai_comparison` starts today's session or resumes its
  checkpoint after an interruption. A local lock prevents duplicate workers.
- `--standby` waits up to five minutes for that lock. The worker checks for
  unresolved sessions before loading reviewers.
  On the first upgrade from four books, A through D retain their full history
  and exposure. E and F start with the next new bar. Review counts restart
  at the upgrade time. Historical votes remain in the checkpoint.
  Use matching desktop API and frontend versions. Both panels read only the
  fields validated by the Live AI API. Missing or invalid panels stay hidden.
- `python -B -m scripts.ai_comparison --report` reads the oldest unresolved
  checkpoint first, then defaults to today's session. The same priority
  applies to `--stop` and recovery.
  Missed winners and avoided losses compare each closed A trade against
  fills for the same instrument and M1 signal window. Pending reservations
  are excluded. These counts describe the observed paths, including latency,
  portfolio locks and rejected fills. They do not establish a model's edge.
- `python -B -m scripts.ai_comparison --stop` requests cancellation of pending
  reservations and closure of simulated exposure on available quotes.
  Keep the recorder running until the worker reports stopped.

Each checkpoint records the observed desk control revision. A pause cancels
pending entries and keeps existing positions protected. Missed transitions,
a rebind, a changed scope or a legacy checkpoint with exposure and no revision
trigger exit-only recovery. A flat legacy checkpoint may resume after the
configuration is verified and waiting retests have been cleared.

If the worker reports `RECONCILIATION_REQUIRED` while draining, check
`--report` and the session's `book.json` for blocked symbols and reasons.
Keep the recorder running and preserve the original ledger. Verify the pinned
plan, dated registry and quote evidence before resuming. An unpriced position
stays open until it can be reconciled. Never reset the ledger or relabel a
position to clear an unresolved session.

The session follows the diagnostic scanner's 20:45 UTC cutoff. The worker
begins closing one minute earlier with the default configuration. Each UTC
day has its own ledger under `MARKET_DIR/ai-data/fx-comparison/YYYY-MM-DD/`.
The live panel reads a separate summary. Net results and drawdown use closed
episodes in USD cents, including costs. Review the exit reasons before using
results from sessions affected by missing or delayed quotes.

## Following the eight rejected entries

`python -B -m scripts.ai_rejected_watch --day YYYY-MM-DD` starts or resumes
the separate local replay for the original UTC session date. The watcher
selects the first eight setups rejected by all three reviewers after the
six-book launch, ordered by signal time and setup ID. Each reviewer must
return a valid veto during the one-minute window. Errors, expired reviews
and missing features do not qualify. The watcher verifies the original
session and setup IDs on resume and on every refresh. A legacy replay
without those IDs cannot be resumed safely. It only reads the
paper checkpoint and MetaQuotes-Demo tick history.

Each hypothetical position uses the first tick at least 250 ms and strictly
less than 30 seconds after the setup. If no such tick is available the
watcher waits for history and never substitutes a later entry. Each entry
uses 1,000 units, a 10-pip stop and a 30-pip target. Positions can
overlap and bypass approval, retest and portfolio limits. These are separate
what-if outcomes. No live or paper reservations are created. Net marks
include the entry fee. Exit estimates and settled results include both
fees and one point of slippage on each side. No overnight financing is modeled.

The worker reads intervening ticks every five seconds, testing bids for
buys and asks for sells. It records the first crossing even when the price
reverses before the next check. It requires the saved mark to overlap the
retrieved history after a break. The local terminal and worker must stay
available for live updates. After a restart use the same session date.

The **Live AI** page shows replay P&L next to the six books. The session
folder contains `rejected.json` for resumption and `rejected.csv` for
minute snapshots and changes in trade counts. All CSV timestamps are UTC.
Replay and paper updates have separate timestamps. Active snapshots older
than 30 seconds are marked stale. A paused replay retains its last timestamp
and marks until resumed. A completed replay can still show stale
paper data until the worker reports a final stopped book.
The six books retain their session cutoff. Their final values remain in
the comparison while the replay continues until all eight exits are recorded.
