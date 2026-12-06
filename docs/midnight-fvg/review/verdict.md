# Independent review verdict

**The corrected historical run at `77c045934fccfe44d1c88b37f0e42db029aa8b35` reproduces from a clean Windows checkout. All 110 baseline orders and all 93 modeled fills match the locked independent reconstruction.** One baseline time exit depends on an unspecified freshness interpretation. The strict workflow correctly admits zero historical trades. Its real-data execution and profitability remain unverified.

| Question | Verdict | Evidence |
|---|---|---|
| Do both workflows reproduce from the pinned inputs? | Pass. All four rerun artifacts are byte-identical, including the receipt. The three pre-reveal blind inputs retain their original hashes. | [Rerun SHA-256 values](final/rerun-checksums.json) |
| Did the detector create or miss an actionable baseline signal? | Pass on the complete archived population. Zero false orders and zero missed orders. All frozen swing, MSS, tick-volume median, 15m context and 3m gap fields agree across shared arms. | [All candidate comparisons](final/case-comparison.jsonl) |
| Do execution quotes and performance match? | Entry agreement on 93/93, exit quote and realized R agreement on 92/93. All 24 published metric groups reconcile to the ledger under its stated close selection. | [Reconciliation](final/comparison-summary.json) · [Case adjudications](final/adjudications.json) |
| Does replay expose only information available by its cutoff? | Pass in 456 sampled variant/cutoff checks on 14 pair-dates. Removing all later raw quotes preserved every compared session and candidate record. Projecting batch events to the cutoff matched every sampled event prefix. The real HTTP endpoint matched at both chart intervals across 668 GETs and wrote zero operator decisions. | [Cutoff probe](final/cutoff-probe.json) · [HTTP replay probe](final/replay-http.json) |
| Does the strict workflow fail closed and handle the defined gates? | All 1,895 historical candidates were blocked by the unavailable point-in-time calendar. All 23 independent gate, sizing and management fixtures and three additional strict MSS/FVG sequences passed. Historical downstream performance has insufficient evidence. | [Gate fixtures](final/strict-fixtures.json) · [Causal sequences](final/strict-sequence.json) |

## Blind comparison and sample

The reviewer locked predictions before opening the tested engine or its outputs. The [prediction ledger](blind-predictions.jsonl) covers both pairs on all 261 scheduled dates. The published results contain 1,044 variant/session rows, including nine interrupted pair-dates per variant. The first complete held-out no-arm session was September 7, 2026 on each pair. Independent raw scans and the final ledgers all report zero candidates on those two inspections. The [pre-reveal lock](blind-lock.json) records the inputs, interpretation and timestamp.

The [held-out table](final/selected-heldout.md) covers both branches and pairs. The first dated held-out closed, rejected and unfilled case per available pair/branch was selected. GBP/USD short had no held-out unfilled case. The [paired case records](final/paired-workflow-cases.json) give baseline and strict results, zones, volume, actual events, raw expected quotes, NY/IST time and replay locators. They include every observed June 12 reference-day arm.

| June 12 reference | Manual entry / stop / target | Planned R | Mechanical baseline on MetaQuotes-Demo | Strict |
|---|---|---:|---|---|
| GBP/USD short, FP Markets | 1.34059 / 1.34108 / 1.33961 | 2.000 | No short order | Calendar unknown |
| AUD/USD short, OANDA | 0.70360 / 0.70400 / 0.70280 | 2.000 | No short order | Calendar unknown |
| AUD/USD long, OANDA | 0.70252 / 0.70212 / 0.70355 | 2.575 | No long order. The observed closing break failed volume. | Calendar unknown |

A separate GBP/USD long on June 12 broke structure on 515 ticks versus a median of 318.5. Its frozen MetaQuotes-Demo levels were 1.34079 entry, 1.33832 stop and 1.34573 target. The modeled time exit returned +0.206478R. The alternate-feed observation cannot establish the exact screenshot-feed signal or fill.

## Remaining differences

The locked oracle found 1,909 baseline arms. The engine recorded 1,893. All 16 extra blind arms would become knowable at exactly 05:00. The engine excludes that instant from the half-open scan window. The reviewer accepts that interpretation. None could result in an order. The original blind differences remain visible beside their [final adjudications](final/adjudications.json).

On AUD/USD short `766437cb803737321849` on December 3, 2025, the first session-end ask was 0.65818 at 05:00:05.092 NY. The engine booked −0.413333R. The blind oracle classified the open position as unresolved because the quote arrived after five seconds. The baseline specifies a sixty-second quote-gap ceiling and uses “fresh” for the session-end quote without providing a separate numeric baseline threshold. The five-second setting is explicit only in the strict configuration. Both the data and divergence are reproducible. The economic rule verdict is **insufficient evidence** for this case. It affects development results only.

## Performance and execution limits

| Baseline split | Closed | Wins / losses | Aggregate modeled net R |
|---|---:|---:|---:|
| Development | 64 | 23 / 41 | −5.151343 |
| Held out | 28 | 10 / 18 | −1.034740 |
| Known reference | 1 | 1 / 0 | +0.206478 |

The quoted results include the reported development time exit. The [published metrics](../run-v1/metrics.json) report denominators, exclusions, drawdown and profit factor separately by pair, side, split and variant. All 24 groups independently reconcile. The 66 held-out dates per pair use the same chronological boundary. The observed baseline had negative aggregate held-out R. The strict zero-trade run has no return estimate. Commission and extra slippage are modeled zero. Network arrival, order queuing, actual venue fills and historical revisions are unobserved.

The strict hypothesis inputs are computable from prior bars. Persisted candidate evidence appears after the trigger bar closes. Since the historical calendar blocks every case, the sample cannot establish what an operator saw in a qualifying strict pre-trigger workflow. The synthetic cases verify defined gates, including distinction between one MSS and a separately confirmed gap. They cannot establish performance.

## Corrections and reproducibility

The [initial findings](initial-findings.md) preserve the original outcomes. The corrected commit removes all 445 stale zone references, resolves all previously observed quote-count/midnight cutoff disclosures and four premature session-end terminal events, and cancels strict pending orders on lost five-second quote freshness. It also preserves output and input bytes across a native Windows Git checkout.

From a clean checkout of the tested revision, use the documented command with a new output directory. The reviewer used the local archive at `K:\Projects\TradeForge\storage\midnight-fvg-quotes-v1`. There were no checksum exclusions or volatile fields.

```text
python -m scripts.midnight_backtest --data DATA --manifest docs/midnight-fvg/manifest.json --out NEW_DIRECTORY
```

The [independent oracle](blind_oracle.py) uses the archived quote bytes and has no TradeForge imports. The [metric/case audit](compare_ledgers.py), [physical cutoff audit](check_cutoffs.py) and [production HTTP audit](check_replay_http.py) can be rerun with their documented command-line arguments. Browser drawing and screenshot interaction are covered by the operator verification in the main review index. This independent review exercised the replay API and its returned candles and evidence.
