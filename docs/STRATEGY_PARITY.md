# Was the same trade possible?

Open **Learning Journal → Browse methods → Replay comparisons**. The historical side receives a frozen example. The streamed side evaluates the information available at each step. Both sides must agree on the normalized decision, clock, executable price, fill time and outcome. The panel displays times in IST. Receipts keep integer UTC milliseconds and scaled prices.

## Read two examples

1. Select **Opening range** and **NSE delayed**. The last completed trade minute becomes known at 09:22:01.005 IST. The first later quote arrives too early for the 250 ms delay. The eligible book 295 ms after the decision offers 102.15. One paisa of adverse slippage produces a simulated price of 102.16. Change to **NSE thin book**. A buy signal survives while the fill disappears. Inspect the ordered depth and budget reasons.
2. Select **EURUSD · M1 gap retest study**. With **Same batch only**, ticks at or before publication cannot fill the position. With **Published retest**, an observation one millisecond later opens at 1.04321 including spread and one point of slippage. **Spread withdrawal** shows why even a confirmed retest can fail to fill.

A matching refusal matters as much as a matching trade. The cash peer example reports the historical and streamed reason codes separately. Both explicitly withheld the decision because the required peer was absent.

## Boundaries of the evidence

| Family | Comparison | Scope |
| --- | --- | --- |
| Schema 2 | Sealed BID prefix versus the recording forward desk and its publication fence | One M1 market order study, including pre-publication prices and a changed spread |
| Midnight | Native batch evaluation versus the monitor on physically truncated prefixes and quote-by-quote entry | Five frozen variants, first execution or veto before a further M3 thesis update, supplied calendar and prior context. Peer confirmation is a separate submission check. |
| Three-candle CRT | Native historical studies versus ordered tick and closed-bar state | Eight selected branches including child and peer refinement, session cases, Phase 7 and NY close or observed intrabar cases. The registered forward study still requires its pinned archive. |
| NSE and BSE cash | Opening-window trade bars versus native incremental paper decisions | Opening range, VWAP and trend, including missing peers, latency and empty depth. Volume is measured from a synthetic zero starting point. |
| Daily FX and India | Historical positions and fills versus the closed prefix and a separately evaluated next open | First eligible SMA and breakout transitions, withheld future bars and flat controls. No real carry or holding history. |

These receipts use artificial observations and the stated timing assumptions. Immediate receipt is modeled in CRT and Midnight. No saved user strategy, provider connection, broker execution, profitability or automatic promotion is certified by this sample set. Related versions in the compatibility report can still have different requirements.

## Verify and recover

Use `python -B -m scripts.verify_strategy_parity` in the project environment. The verifier rebuilds both paths offline and checks the packaged receipt set byte for byte after newline normalization. It never queries the user's archives. The report endpoint reads only packaged evidence. It rejects missing or stale engine pins, inconsistent clocks, altered receipts or unequal paths.

After a reviewed change to inputs or implementation, run the same command with `--write` in an isolated worktree. Inspect the changed decisions, run the focused tests and repeat verification without the flag. The input and implementation hashes identify the scope of each comparison. Preserve previous evidence in version control. To roll back, restore matching source, report and Journal revisions together.
