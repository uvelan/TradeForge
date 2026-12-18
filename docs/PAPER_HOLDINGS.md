# Paper holdings and swing practice

Open **Portfolio → Swing and investments**. The 25-event example is a read-only preview. Step back from the delisting to see the last raw close, then step further back to inspect the split, the sale, and the change in dividend entitlement. The preview uses synthetic inputs and requires no account, price feed, or stored portfolio.

Choose **My portfolios**, enter an exact local book name, then choose **Load portfolio**. A new name starts empty. Set a simulation day and starting cash, confirm the paper entry, and create the book. Subsequent events each require confirmation. Reopen the same name to continue. Use another name for a different history. Book names use 1–48 ASCII letters, digits, underscores or hyphens. The name `practice` is reserved.

The ledger accepts synthetic decisions and raw session prices supplied by the operator. It has no authority to place orders, move funds, change intraday positions, satisfy win targets or contact providers. An investment and a swing in the same listing have separate lots. They compete only for the same simulated cash within this book. All examples and policies below are simulator conventions.

## Follow one decision

1. Open with INR 5,000.00 on 2026-01-21. Plan a daily investment purchase of four synthetic NSE ACME shares, ISIN `INE000A01001`, with maximum price INR 1.10, fee INR 0.03 and review date 2026-02-02.
2. The plan reserves INR 4.43. No position exists yet. On 2026-01-22 enter raw open 1.05, high 1.20, low 1.00 and close 1.15. An optional adjusted close of 0.55 is for comparison only.
3. Four shares cost INR 4.23 including the fee. Settled cash is INR 4,995.77. The raw mark values the position at INR 4.60, so unrealized gain is INR 0.37.
4. After this session plan a sale of two shares at a minimum of INR 1.05. Enter a 2026-01-23 open of 1.05 and an enclosing session range. With no fee the sale produces INR 2.10 of unsettled cash and realizes a loss of INR 0.01. The two remaining shares retain INR 2.12 of cost. Advance to 2026-01-27 to settle the sale in the example calendar.

## Chronology and pricing

- Use nondecreasing simulation dates. The local cutoff uses IST. Import same-day corporate changes before the session they affect. Record a due session before a closing signal on that listing. A missing swing session or pending instruction blocks advancing beyond its due date. A pending instruction may be cancelled explicitly.
- D1 decisions target the next eligible opening. W1 decisions require the final eligible day of the ISO week. Cash schedules use the local dated calendar, including overrides. Unknown coverage blocks a plan or session. BSE needs its own calendar. A submitted order or open swing fixes the next simulated session even if the local schedule later changes. Rebuild in a different book to model calendar corrections.
- A buy reserves the limit value and fixed fee. A sale reserves its position through a single pending instruction per listing and horizon. Opening prices outside the limit expire that instruction. The opening ask prices FX buys. The raw opening bid prices FX sells. Enter raw OHLC bids for FX and raw traded OHLC for shares. A missing observation is never filled by carrying a previous quote forward. The last supplied mark retains its date.
- Investment purchases require a future review day. A new purchase sets the holding's next review. Reaching it sets a review flag. It cannot force a sale.
- Swing purchases require a stop below the limit and a maximum number of held sessions. A gap through a prior stop exits at the opening price. Event risk exits the swing at the open and prevents new buys. A time exit takes place at the opening after the allowed sessions. Those protections precede a voluntary sale. An existing stop reached during a session executes at the stop under the raw range assumption. The close can raise a trailing stop only for later sessions. A proposed entry already below its stop is rejected.
- FX is an unleveraged, long-only weekday simulation for EURUSD, GBPUSD, AUDUSD and NZDUSD in multiples of 1,000 units. Enter signed USD financing per 1,000 units per elapsed calendar day. Friday to Monday applies three days. At each close the next debit is reserved. If unaffordable the position closes at the raw close. Missing financing, unsupported pairs and investment FX are rejected. There is no automatic currency conversion, live rollover schedule or broker margin model.

## Cash and lots

The UI takes currency amounts in major units. The local API takes whole paise and cents. Share prices use scale 100 and FX prices use 100,000. Per-share average cost is a reduced fraction in native minor units. Each FIFO lot retains its original execution quantity, price and entry fee. On partial sales the disposed basis is the floor of the cumulative sold fraction of that lot's cost. Residual cost stays with the unsold units. A whole-lot disposal releases the exact remainder.

Share proceeds settle on the next simulated opening date. FX sale proceeds settle immediately. Dividends enter unsettled claims until their payment date. Settled balance less pending purchases and reserved financing is available to spend. Realized P&L is net sale proceeds less disposed basis. Fees are already included. Unrealized P&L uses the last raw mark less remaining cost. Unknown marks propagate to the currency total.

Each reload verifies the chain of receipts, pinned inputs, results, holdings and latest pointer, then checks this equality independently for each currency.

```text
settled balance + unpaid claims + remaining cost
    = opening cash + realized P&L + dividends earned + signed financing + net conversions
```

A conversion debits source amount plus source fee. Enter a positive rational INR-per-USD rate. The credited destination amount rounds down to a whole minor unit. A zero credit or overdraft is rejected. No combined account value is inferred without a rate.

## Corporate evidence

Use an explicit paper action or select an existing company-history receipt. The latter requires the issuer, venue, symbol and receipt. The ledger checks the dated listing, issuer record and local receipt time by the simulated day's cutoff. It pins the listing and record receipts and the later availability time. Filing revisions link to their predecessor, with the previous version visible by stepping back. Filing values do not supply prices or trade decisions.

| Event | Simulation behavior |
| --- | --- |
| Dividend | Last quantity before the ex date across both horizons, multiplied by paise per share. A sale on the ex date preserves entitlement. A purchase that day adds none. Corrections replace unpaid claims or post the difference once after payment. |
| Split and bonus | A split ratio is total new units per old unit. A bonus ratio is additional units per old unit. Preserve total basis, adjust protection upward to whole paise from original terms, cancel pending instructions and clear the stale mark. |
| Rights | Record whole entitlement, remainder and subscription price for review. Exercise is manual outside this ledger. |
| Symbol change | Retain the original venue and ISIN and use the new symbol for later events. |
| Merger or delisting | Keep outstanding units and basis visible, clear marks, cancel pending instructions and freeze the listing. No proceeds or replacement shares are invented. |
| Fractional units or retroactive restatement | Freeze for review if a whole-lot transformation is impossible or a change would rewrite a later session or entitlement. Rehearse corrected chronology in a new book. |

Use a stable action ID and the current action's `ref` as `replaces` for a direct correction. A corrected company import uses the source predecessor receipt. The issuer and listing must agree. Apply multi-listed actions separately for each held venue. Reapplying a known source receipt on the same listing cannot pay it twice. Unsupported changes to entitlement date or event type require a new chronology.

## Local API and recovery

Use the research router at `/api/markets/holdings`, mounted in the desktop app at `/research/api/markets/holdings`. Only a trusted local client can write. Every result identifies its mode as `PAPER` and has `order_authority=false`.

| Request | Result |
| --- | --- |
| `GET /holdings?portfolio=trial` | Current simulated book, with empty revision zero for a new name. Optional `through=N` selects a prior revision. |
| `GET /holdings/example?through=18` | Preview through the partial sale, with no persistence. Omit the cutoff for all 25 events. |
| `POST /holdings/example` | Explicitly append a practice prefix using `through`, `expected_head` and `consent=true`. Retries never rewind. |
| `POST /holdings` | Append one typed event to a named book. Send `expected_head=null` for creation and the latest returned head thereafter. |

Example creation payload in minor units

```json
{
  "portfolio": "trial",
  "expected_head": null,
  "consent": true,
  "event": {"kind": "OPEN", "key": "start", "day": "2026-01-21", "inr": 500000, "usd": 0}
}
```

Each event has a unique `key` of 1–64 letters, digits, underscores or hyphens, and an ISO `day`. Use an opaque key without account details. The discriminated models in [holdings_contracts.py](../research_backend/app/holdings_contracts.py) specify validation.

| Kind | Additional fields |
| --- | --- |
| OPEN | `inr`, `usd` |
| SIGNAL | `venue`, `symbol`, cash `isin`, `horizon` (INVEST or SWING), `period`, `side`, `quantity`, `limit`, optional `fee`. Purchases add `review_date` for investments or `stop`, `max_sessions`, optional `trail` and FX `financing_per_day` for swings. |
| SESSION | `venue`, `symbol`, `open`, `high`, `low`, `close`, FX `ask`. Optional `event_risk`, `exit_fee` and `adjusted_close`. |
| CANCEL | `venue`, `symbol`, `horizon` |
| ADVANCE | No additional fields. Apply due claims without generating a price. |
| CONVERT | `source` (USD or INR), `amount`, `rate_num`, `rate_den`, optional `fee` |
| ACTION | `venue`, `symbol`, `action_id`, `action`, `ex_date`, optional `record_date`, `payment_date`, `replaces`. Terms use `cash_paise` and payment date for dividends, `new_units` and `old_units` for ratios, `price_paise` for rights, `target_isin` for mergers, or `new_symbol` for a rename. |
| COMPANY | `venue`, `symbol`, `issuer_id`, `receipt` |

The response includes `revision`, `total`, `head`, `as_of`, `cash`, `positions`, `orders`, `unsettled`, `actions`, `filings`, `history` and `exceptions`. One session can contain several effects. Purchases and source debits are negative, net sale proceeds and destination credits positive. Use the full session's `effects` for those individual fills.

Books are append-only, bounded to 2,048 events and replayed locally from private `HOLDINGS_V1/` receipts. An exact command retry returns the latest book. A conflicting key, stale head, failed reconciliation or chronology conflict rejects the write. On conflict reload the latest revision and inspect the history before deciding whether another event is needed. An integrity error requires recovery from verified storage. Existing holdings and intraday accounts never participate in this replay.
