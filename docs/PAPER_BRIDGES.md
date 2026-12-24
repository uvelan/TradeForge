# One paper session across FX and Indian cash

Lesson `paper.reservations.v1` · The [driver](../research_backend/app/paper_session.py) is an internal simulation interface. It has no order endpoint or timer. Starting a capture grants no permission to trade. It takes an explicit session, an independent paper account and one to four active lanes drawn from a current dated registry. Other observed instruments cannot open positions. The original historical FX and cash engines retain their earlier semantics.

## Replay the known answers

Run the focused integration tests from the repository root in the project environment with provider access disabled.

```sh
python -B -m pytest -q research_backend/tests/test_paper_session.py
```

The [fixture](../scripts/paper_example.py) uses synthetic books in temporary profiles. It calls no provider. It also runs an AUDUSD reservation, fill, exit and retry during the isolated PostgreSQL migration rehearsal. The supplied rates, tariffs and rule choices are teaching examples. They provide no profitability evidence.

### Follow a synthetic FX signal

1. Observe EURUSD, GBPUSD, AUDUSD and NZDUSD together. The version 2 trigger uses three completed M1 bid candles, their publication boundary and the existing fair value gap evaluator. Flat candles at 1.10000, 1.10020 and 1.10041 form the example bullish gap. Its bearish counterpart permits a short. The trigger supplies direction only.
2. A fresh post-close bid of 1.10040 returns inside this 41-point gap. The ask is 1.10045, so the five-point spread fits. With the same quote after latency, buy 1,000 units with one point of adverse slippage. The simulated entry is 1.10046, stop 1.09946 and target 1.10346. One pip is ten points and is worth ten USD cents for this quantity. The 350-cent charge per standard lot rounds up to four cents per fill.
3. The planned ratio is 3.00. With the exit slippage and both charges, risk is 109 cents and reward is 291 cents. The effective ratio is 291 ÷ 109, about 2.67. A minimum of 3.00 rejects this setup. The executable entry already includes the spread.
4. With a lower threshold and enough capital the account holds the risk. A quote 249 ms later cannot fill a 250 ms delay. A fresh unchanged quote at 250 ms can. At a bid of 1.10346, the closing price is 1.10345. The episode earns 299 cents before commission and 291 cents net. All four synthetic pairs together earn 1,164 cents.
5. Replay the same command. The original receipt and cash balance must be identical. Changing a command's conversion or flatten flag is a conflict.

### Follow a synthetic Indian cash signal

Use seven completed M1 bid closes in paise of 10000, 10100, 10100, 10100, 10100, 10100 and 10200. The preceding five-bar mean exceeds the preceding six-bar mean and the last close rises. This long-only rule uses no assumed trading volume. A flat last close is a near miss.

The cash order buys 100 shares at 10210 including one tick of slippage. At a bid of 10510 it sells at 10505, earning 29500 paise gross. The fixed v1 engine model charges 430 and 711 paise on NSE, leaving 28359 paise. On BSE the charges are 438 and 719 paise, leaving 28343 paise. A supplied dated tariff must match the venue and day. The hold uses the largest modeled per-side charge at entry, stop or target. Postings use the actual per-fill breakdown. Check `native_net` separately from rounded USD postings. Missing valuation blocks new risk. A protective exit can leave a visible unsettled amount.

## Operating boundaries

- An open MT5 position can show `HOLD / NO_TICKS` when the price is over ten seconds old. The recorder must still be active, with consecutive verified empty polls from the last quote batch through a current source cursor. No stale price can fill an order, support new risk or supply unrealized P&L. A stop, target, time exit or flatten request stays pending until a fresh executable quote arrives. A stalled recorder or missing coverage still invokes the unpriced-position safeguards.
- Use `start(Session(...))` once for a new pool. The session pins the account, registry, active observation revision, cost rules and baseline definitions. Invoke `step(portfolio, command, conversion=...)` on each update. Use a distinct command ID per cycle and reuse it for transport retries. The local simulation caller supplies dated conversion evidence. No external currency source is inferred.
- Each cycle reads the current verified book and all changed occurrences under the ledger writer lock. Close or cancel first, then process existing holds, then evaluate idle lanes by identity. Matching identical timestamps can latch an exit. Execution requires a newer observation. A protected position with missing prices remains unresolved until a fresh book returns.
- For MT5, the simulator takes the first verified tick at or after submission plus the configured latency. It uses source order for equal timestamps and selects each pending pair's quote before updating portfolio marks. If the first tick fails a spread, freshness or risk check, the simulator cannot substitute a later tick. Subsequent stop or target touches in the same batch latch a protective exit. Missing first occurrences and ambiguous bursts from sampled feeds still cancel with `MISSED_FIRST_QUOTE`. An unavailable, revised or stale source also blocks entry. Cash entry requires enough displayed depth after the queue. Protective partial reductions remember how much was spent at the same price.
- The initial policy permits one reservation per lane. Cancellation uses that attempt. A cycle with `flatten=True` cancels holds, requests reductions and suppresses new entries for that cycle. Persistent emergency controls, retry policy and per-session win targets are separate work. Do not rely on a single flatten request to resolve an unpriced position.
- Times are relative to the pinned segment end. The defaults cut off entries five minutes before the end and seek a time exit during the last minute. If the driver stops, no fill is synthesized. A replaced registry or missed close requires reconciliation. The session never trades from observation-only rollover.
- Read `latest(portfolio)` and `paper_ledger.audit(portfolio)` to compare the cycle head, action receipts, native movements, pending orders and open inventory. Internal rows are excluded from generic reports. Decision events use the existing local outbox and honor its delivery settings.

## Recovery

Stop advancing the simulator, retain the full profile with the observation evidence, session records, event history and pool chain together, and compare the latest cycle head with the ledger audit. An inconsistent head blocks advancement. Restore only to an isolated verification profile. For code rollback, preserve those records and disable the driver before reverting the bridge. Keep session-owned portfolios isolated from earlier accounting tools.
