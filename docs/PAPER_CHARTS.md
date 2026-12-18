# Follow four paper charts

Open **Paper charts** in the Market Terminal, Paper trading workspace or Indian market overview. The window reads the existing supervised paper accounts. It never starts observation, writes a decision or sends an order. **Freeze view** pauses only the display. Use **Paper trading controls** under Data and practice to pause the simulator.

## A guided example

1. Choose **Four-symbol demo**. All prices, fees, fills and times here are invented. The four instruments show a completed FX trade, a short FX position, a reduced NSE position and a blocked BSE attempt.
2. Select **EURUSD · Open** in the decision history. The receipt shows a 1,000-unit simulated position before the winning exit. The stop and target are independent levels. The closed result and later win lock must be absent.
3. Switch between bid and ask. The shaded gap uses bid candles. The long position would close against the bid. A short closes against the ask. A dashed vertical line indicates a gap. A hollow body marks a forming candle. Use the arrow keys on the chart to inspect open, high, low and close.
4. Return to the latest cut and inspect **SYNTH · Reduced**. Five shares remain. The partial sale changes the realized result without adding a win. Expand the chart to inspect price markers individually, including simultaneous actions.
5. Choose **Follow paper** to return to the local profile. An empty screen means there is no active book to show. A missing or stale price cannot establish a current exit valuation.

## What is pinned

The local projection follows incremental events every two seconds, with a snapshot fallback for an expired cursor or changed instrument set. The window contains up to 60 one-minute observations and 32 recent receipts per active currency pool. Simultaneous account effects in one worker cycle share a receipt. A rewind includes the whole cycle. Delivery state on an old receipt describes what was queued then. Current delivery results remain in the live inbox.

On each tile the plan ratio comes from the entry geometry. The effective ratio includes modeled charges and slippage. Open risk uses the conservative ledger model. Open P&L uses a current executable side before exit fees. Realized amounts include fees and reductions already posted. The primary paper rules have fixed stops. The view draws the levels and events that exist, including the original proposal and actual fills. Shadow and peer sections remain empty until the corresponding strategy supplies that evidence.

Unavailable or changed historical evidence is rejected. Resume the latest view to request a fresh snapshot. A display disconnection does not cancel pending entries or flatten exposure. Revert the chart buttons and read-only routes together if needed. All price evidence and ledger receipts remain in their original stores.
