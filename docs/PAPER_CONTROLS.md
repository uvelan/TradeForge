# Paper protection and daily goals

Lesson `paper.reservations.v1` · Open **Data and practice** in the Indian market workspace and expand the instrument setup and paper controls. Both FX and Indian slots use this shared panel. Observation and simulation have separate consent. The paper worker starts disabled. These controls cannot submit practice or real orders.

## Set up a simulation

1. Review a registry for the desired date and start continuous observation only after confirming the feed. The simulator uses only the current interactive recorder's generation. A browser tab can close. The interactive backend and recorder must remain running. The headless supervisor does not log into providers or run this simulator.
2. Select one to four instruments across the observation groups. Unselected instruments are observation only. Confirm the USD and INR paper balances, minimum effective reward per unit of risk, daily win target, maximum attempts and cooldown. Enabling creates independent native books as needed. No conversion or shared USD and INR total is assumed.
3. The desktop presets hold 1000 FX units per order or one whole share. A single trade can reserve up to 1% of its pool's starting capital. Total downside and daily loss are capped at 2%, drawdown at 5%. The FX preset uses a standard 100,000 unit lot with a simulated 350 cent per-lot charge per side. Cash uses the existing v1 simulation fee model and requires depth. See [the price and fee examples](PAPER_BRIDGES.md).
4. The signal uses completed M1 bars. The initial FX stop is ten pips, and cash uses at least twenty ticks. The target is three times the stop distance before costs. Effective R:R includes fees and slippage. Too high a threshold can prevent all entries. A win target is a stopping rule. Zero trades and losing days are possible.
5. The panel shows signed open quantity, net closed results in the native currency, profitable episodes, target touches that led to closure, attempts and current restrictions. Use the activity inbox for the ordered decisions and lock events. No external channel is enabled by this workflow.

## FX gap entries

The gap must be at least as wide as the current ask minus bid. The paper monitor checks this at formation, while waiting for the retest and on the first executable quote after the reservation. A wider spread rejects the setup or cancels the pending entry (`FVG_BELOW_SPREAD`). A later, cheaper quote cannot replace that first executable quote.

`WAIT_RETEST` uses no attempt. During the minute after formation, a fresh bid must pull back into a bullish gap or rise into a bearish gap. A touch at the near edge counts only after price has moved away from it. A stationary bid at the edge does not qualify. Crossing the far edge while waiting invalidates the setup (`FVG_INVALIDATED`). A pause, a break in the evidence or a new completed bar clears the wait. Only a reservation consumes an attempt. Open positions keep their original exits.

## Keep the daily goal honest

- A reservation counts once, including when later cancelled or expired. A retry requires remaining attempts, an elapsed cooldown, a different qualifying bar and all current checks. A gap, stale price, issuer lock or uncertain first executable quote can prevent a fill.
- An explicit FX paper attempt reset records the number of prior reservations in the session receipt. The displayed attempt count starts again at zero for that pair. Prior reservations still count toward realized results, win and loss limits, cooldowns and duplicate protection. The next FX session starts with the usual budget. The running monitor never resets an exhausted budget automatically within a session.
- The complete episode determines the result. Subtract entry charges and add every reduction's net cash flow. Ignore partial profits until inventory reaches zero. Count a strictly positive final net once, even on a profitable time exit. Track a target exit independently. A breakeven result earns no win.
- Removing and reselecting a slot preserves consumed decisions and counters. The two cash listings of the same ISIN also share issuer restrictions. Account terms stay pinned when changing slots. The driver supports per-instrument policy overrides in isolated sessions. The desktop applies one confirmed set of limits across the selected symbols.
- FX sessions roll at New York 17:00 with daylight-saving changes. The UTC recording-day boundary also closes out intraday exposure before that dated registry ends. It cannot reset the FX loss budget. Indian counters use the local trading date across all segments. A later session needs a current explicit registry with the same mappings, fresh observations and reconciliation. Inferred observation days alone cannot unlock execution.

## Try the synthetic exercise

Run `python -B -m pytest -q research_backend/tests/test_paper_runtime.py` in the project environment. The test creates private temporary profiles and synthetic prices. The cash example loses its first attempt, then wins on a second attempt with a partial exit. A repeated close returns the same receipt. A third request encounters the win lock. Another case replays a completed FX episode, removes the instrument and adds it again, and verifies that a new eligible day carries forward cash while reopening the goal budget.

## Pause and recover

**Pause** cancels all pending entries in the same transaction as the command. Protective exits continue. Change the selected symbols only while paused and flat. Confirm the new observation plan and resume separately.

**Emergency stop** cancels pending entries and latches reductions across restarts. A missing quote leaves the position visibly unresolved. Restore observation for the original instrument and mapping. A replacement observation plan can supply protective prices under the emergency latch. It cannot open a new position. Reconfirm the plan while flat and paused before resuming. A changed mapping or inconsistent evidence requires manual reconciliation. Never assume an exit occurred during downtime.

If the worker reports a reconciliation problem, keep entries paused. Preserve the profile, registry, recording blocks, control head, session and ledger history together. Compare the latest cycle and account head on an isolated copy before recovery. For rollback, resolve open inventory, pause the worker and disable its lifecycle and routes before reverting code. Preserve the locked paper portfolios. Older releases cannot interpret the supervised session policy.
