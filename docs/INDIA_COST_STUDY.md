# India one-share cost and exit comparison

Use the trusted local [Upstox training archive](INDIA_UPSTOX_TRAINING.md) from 2022 through December 23, 2026. Supply the monthly stock and index pages, the yearly prepared dataset and the parent directory of the two walk-forward model folders. The CLI reads these three existing directories offline. Keep the inputs and output private.

```powershell
python -B -m scripts.india_cost_study $raw $dataset $models NSE > .tradeforge-local/nse-cost.json
python -B -m scripts.india_cost_study $raw $dataset $models BSE > .tradeforge-local/bse-cost.json
```

## What the comparison measures

Each venue has five chronological test intervals starting in 2023. The reader checks dataset hashes, validation winners and thresholds, model snapshots and every test prediction, then reproduces the test feature rows from the stock and index pages. The training loader also reads labels for data validation. Decisions use the original score cutoff and completed history. The date population comes from the frozen test archive, so completely absent dates are outside the denominator. Each represented date has 630 possible decisions. The coverage breakdown distinguishes absent or quarantined listings, missing or zero-volume minutes, missing index context and actual scores. Gaps remain gaps.

Each policy and slippage level has a separate one-share book. The cap stays at 100,000 paise per venue including earlier losing trades, purchase price and flat-price fee reserve. Losses accumulate across sessions and model changes. Gains never raise the limit. Each session allows one position at once, up to three fills, no repeat symbol, one minute of cooldown and no entry after a win. Signals at the same time use the existing listing order. Never pool venue totals.

| Policy | Single change relative to timer |
| --- | --- |
| timer | Use the frozen candidate and the original 15-minute signal timer |
| cost | Require the past 15 completed bars’ range to cover twice the estimated round-trip fees and slippage combined, priced at the decision close with 2 basis points per side |
| stop20 | Exit on a 20 basis point stop, with adverse opening gaps filled at the lower open |
| without_hdfc | Exclude HDFCBANK to measure substitutions and concentration |
| liquid30 | Require 30 consecutive minutes with positive volume, including the signal bar |
| rules | Admit every scored row to the same risk checks, ignoring the model threshold |

The no-trade comparator earns zero. Suffixes 0, 2 and 5 specify additional adverse basis points per side, rounded up to whole paise. All arms include modeled charges. The cost filter uses the same fixed hurdle at every stress level. A historical range cannot guarantee a profitable move.

## Reading the output

Entry uses the next minute close as a proxy near expiry. The timer uses the first traded open from 15 minutes after the signal boundary, approximately 14 minutes after proxy entry. A stop can use the following bar onward. No price is inferred for a gap in trading. If the 360-minute archive ends without an exit print, the position stays unresolved, new entries stop and comparisons with that book are suppressed. Stop touches and OHLC prices cannot establish a fill or quoted spread.

Amounts are integer paise. Net, fees and drawdown include closed trades only. Each scenario includes the full ledger, first blocking reasons, commitment peak, per-symbol attribution and a comparison against the timer at the same stress. Matched deltas use identical entry keys. Omitted and replacement trades are separate. Exclusions can change later trades through the budget and session limits.

These dates were used in earlier research. Keep results retrospective. Require fresh evidence before changing a paper control. This CLI has no promotion path, broker permissions, dashboard integration or running ledger writer. Reverting these additions leaves active books and settings untouched.
