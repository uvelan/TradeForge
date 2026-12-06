# Midnight FVG review index

The chart baseline produced **93 modeled round trips** across the two pairs. Its 28 held-out trades returned **−1.035R** after executable spread and before unobserved broker charges. The owner's strict workflow admitted **zero orders**. Every opportunity failed the historical news-clearance gate because cutoff-vintaged calendar coverage was unavailable. Its profitability and execution fidelity remain unmeasured.

**[Open the 93 trades with charts](trades.md)** · [Download the fill ledger](trades.csv) · [Held-out and reference chart gallery](samples.md) · [Independent AI verdict](review/verdict.md)

## What was frozen and tested

| Item | Durable evidence |
|---|---|
| Run ID | `midnight-fvg-1 / 7aa7fdd5` (receipt hash prefix). [Full run receipt and three output digests](run-v1/receipt.json) |
| Tested engine | [77c045934fccfe44d1c88b37f0e42db029aa8b35](https://github.com/uvelan/TradeForge/commit/77c045934fccfe44d1c88b37f0e42db029aa8b35) |
| Pre-result freezes | [Rule protocol at 88fc97a](https://github.com/uvelan/TradeForge/commit/88fc97a) · [Source manifest at 91b6333](https://github.com/uvelan/TradeForge/commit/91b6333) · [Readable protocol](protocol.md) · [Configurations](../../research_backend/app/midnight_rules.json) |
| Variant hashes | Baseline `01b4624f5341d628e3776f015e99dcc2e968d8f3e08bce42f0bed57821a96b0b`; strict `99411c30855ee17266f9fafd0c510df4b8aca38015a54b266ec7161b87c6641c` |
| Population | [1,044 session/variant rows](run-v1/sessions.jsonl) · [3,788 candidate histories](run-v1/candidates.jsonl) · [24 pair/branch/split metric rows](run-v1/metrics.json) · [638 pinned daily partitions](manifest.json) |
| Review | [Blind predictions and lock](review/blind-lock.json) · [Raw-input oracle](review/blind_oracle.py) · [Original findings](review/initial-findings.md) · [Corrected findings](review/verdict.md) · [Chart cutoffs and replay locators](chart-index.json) |

MSS, FVG and Midnight Model are ICT-framework terms. The strict workflow's structural target and gate sequence and the baseline's fixed 2R target and volume test are separate strategy assumptions. The strict result measures the availability of mandatory evidence. The baseline result measures performance under the declared quote execution model.

## Source and coverage

The requested and evaluated interval was December 1, 2025 through November 30, 2026. A further week supplies historical context only. August 31, 2026 begins the common held-out period of 66 scheduled weekdays. June 12 is a known reference outside the scored splits. Holidays remain in the scheduled-session denominator. Each pair has 194 development, 66 held-out and one reference session. One complete study window requires all 100 constituent 3m bars from midnight through 05:00 NY.

| Pair | Scheduled / complete | Raw quote updates incl. warm-up | Quote updates in study windows | June 12 study window |
|---|---:|---:|---:|---|
| GBP/USD | 261 / 255 | 63,331,160 | 13,119,906 | 27,390 bid/ask updates, 300 observed M1, 100 M3 and 20 M15 bars |
| AUD/USD | 261 / 258 | 44,800,825 | 8,757,245 | 24,477 bid/ask updates, 300 observed M1, 100 M3 and 20 M15 bars |

Both pairs have interrupted windows on December 25, January 1 and June 4. GBP/USD also has interruptions on October 27–28 and November 20. The ledger gives the first missing minute for each. Evaluation stops at the first coverage break. Valid closed prefixes remain inspectable. Tick volume counts recorded quote updates, including repeated prices. Bid prices determine chart patterns. Bid and ask determine simulated executions. File hashes, source rows and original feed order are preserved locally. Shareable evidence consists of derived charts and decision receipts. The full broker quote archive is reproducible locally and is excluded from Git.

The available connected feed was MetaQuotes-Demo. Neither the FP Markets nor the OANDA source archive was available in the supplied materials or configured terminal. The supplied reference contains prices and date but no exact decision timestamps. Differences in server feed, spread and bar construction prevent an exact broker-chart reconstruction. The run models historical quote availability at the event timestamp. Actual arrival, historical revisions, broker commission, slippage, queue priority and per-order latency were unavailable. Extra commission/slippage were modeled at zero and activation latency at 1 ms. Overnight rollover and DST are handled using the broker's specified Helsinki wall clock and the NY zone.

## Results and denominators

| Variant / split | Price-pattern candidates | Qualified | Orders | Fills / closed | Wins / losses | Net R | Max drawdown R |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline · development | 1,371 | 78 | 77 | 64 / 64 | 23 / 41 | −5.151 | 11.852 |
| Baseline · held out | 504 | 32 | 32 | 28 / 28 | 10 / 18 | −1.035 | 5.462 |
| Baseline · known reference | 18 | 1 | 1 | 1 / 1 | 1 / 0 | +0.206 | 0 |
| Strict · development | 1,372 | 0 | 0 | 0 / 0 | — | — | — |
| Strict · held out | 505 | 0 | 0 | 0 / 0 | — | — | — |
| Strict · known reference | 18 | 0 | 0 | 0 / 0 | — | — | — |

Independent variant state accounts for the small difference in candidate counts. An immediately blocked strict candidate does not occupy an arm slot. All 1,895 strict price-pattern opportunities recorded `UNKNOWN_CALENDAR` as their first blocker. Later gates were skipped for admission; counterfactual diagnostics and synthetic gate checks do not supply a historical strict trade. The baseline had 1,893 arms, 260 MSS events, 111 qualifications and 110 orders. At the end there were 1,520 invalidated, 146 rejected, 115 expired, 93 closed, 18 unfilled and one ambiguous candidate. The 18 include the qualified case blocked by pair concurrency. There were no unresolved open positions. No P&L is assigned to rejected, ambiguous or unfilled candidates.

| Held-out baseline | Fills | W / L | Net R | Mean R | Profit factor | Max drawdown R |
|---|---:|---:|---:|---:|---:|---:|
| AUD/USD short | 4 | 1 / 3 | −1.015 | −0.254 | 0.663 | 3.015 |
| AUD/USD long | 7 | 2 / 5 | −2.128 | −0.304 | 0.201 | 2.341 |
| GBP/USD short | 6 | 4 / 2 | +4.524 | +0.754 | 3.262 | 2.000 |
| GBP/USD long | 11 | 3 / 8 | −2.416 | −0.220 | 0.618 | 2.522 |

Every return uses the initial entry-to-stop distance. Counts of wins, losses, breakevens, mean R and profit factor use closed trades only. Profit factor is undefined without losing trades. Drawdown is peak-to-trough cumulative R in exit order starting at zero. A dash denotes unavailable performance for zero closed trades. The two pairs can hold simultaneous positions. Cross-pair net R and drawdown describe a unit-risk ledger rather than compounded account equity.

## June 12 reference marks

The manually supplied plans have no authenticated broker fills. New York midnight was 09:30 IST. The alternative feed's midnight bid was 1.34142 for GBP/USD and 0.70389 for AUD/USD. June 12 raw predecision and tick quotes can be extracted by case ID.

| Manual plan · entry / stop / target | Gross planned R | Baseline detection and execution | Owner strict workflow |
|---|---:|---|---|
| [FP Markets GBP/USD short drawing](references/gbp-short.png) · 1.34059 / 1.34108 / 1.33961 | 2.000 | Four short arms invalidated at their frozen extreme. No qualifying entry or fill. [GBP chart](charts/GBPUSD-2026-06-12-baseline.jpg) | Four price-pattern opportunities blocked on calendar. [Strict chart](charts/GBPUSD-2026-06-12-strict.jpg) |
| [OANDA AUD/USD short drawing](references/aud-short.png) · 0.70360 / 0.70400 / 0.70280 | 2.000 | Three short arms invalidated before entry. No qualifying entry or fill. [AUD chart](charts/AUDUSD-2026-06-12-baseline.jpg) | Three opportunities blocked on calendar. [Strict chart](charts/AUDUSD-2026-06-12-strict.jpg) |
| [OANDA AUD/USD reversal long drawing](references/aud-long.png) · 0.70252 / 0.70212 / 0.70355 | 2.575 | Of five independent long arms, four invalidated and one failed breakout volume. No qualifying entry or fill. [AUD chart](charts/AUDUSD-2026-06-12-baseline.jpg) | Five opportunities blocked on calendar. The supplied low alone establishes neither sweep nor directional reaction. [Strict chart](charts/AUDUSD-2026-06-12-strict.jpg) |

After the one-minute session-end quote grace on June 12, the terminal offers a post-session reference drawing selector. The three manual drawings are hidden during replay before session close and are excluded from both evaluators. The strict historical sample offers no opportunity to verify a pre-sweep hypothesis recorded in real time. Its case diagnostics refer to evidence available at bar open, reconstructed when the price pattern was observed.

The one mechanical trade that day was a different GBP/USD **long**, with entry 1.34079, stop 1.33832 and target 1.34573. It exited on time. Per-candidate step grades, frozen swings, gap geometry and volume values are in the candidate ledger. The overlay check cannot certify proprietary source-chart annotations or discretionary hypotheses absent from the evidence.

## Verify one trade by hand

1. Open the [AUD/USD September 22 chart sequence](charts/4f242f7001569256d0fa.jpg) and its [decision candle in the local terminal](http://127.0.0.1:4180/?midnight=AUDUSD/2026-09-22/baseline&case=4f242f7001569256d0fa&at=1790067240). Use **Market Terminal → Midnight FVG playbook** to choose another workflow, date or pair. The chart steps by the selected timeframe; the evidence remains anchored to the same cutoff when switching between M3 and M15.
2. At 04:51 NY / 14:21 IST, the bid close was 0.71130, above the previously confirmed 0.71114 swing. Breakout tick count was 1,396 against a preceding median of 613. The bullish gap confirmed at 04:54 NY / 14:24 IST. Rewind one candle to check when the entry overlay and paper action become available.
3. The edge limit was 0.71124 with stop 0.70923 and target 0.71526. The ask at row 83,035 reached the entry at 04:55:58.838 NY. The 05:00:00.008 NY time exit sold at the bid, 0.71110, on row 84,457. Net R is (71,110 − 71,124) / (71,124 − 70,923) = −0.06965R.
4. Open **Source candles, gates and quotes** for the evidence chain. **Place paper limit** freezes the operator's decision; **Pass and journal** writes a journal decision without an order. **Draw manual levels** records operator levels separately. In **Learning Journal**, choose **Reopen decision candle**. The automated historical run performed no paper-ledger or broker writes.

## Reproduce

From the PR checkout, use the repository's locked Windows Python environment. `TRADEFORGE_MIDNIGHT_QUOTES` points to the directory of pinned native parquet files. For the owner's existing workspace it is `K:\Projects\TradeForge\storage\midnight-fvg-quotes-v1`. On another installation first export from the connected MetaQuotes-Demo history terminal. A provider revision or differing row sequence will deliberately fail the manifest check.

```powershell
$env:TRADEFORGE_MIDNIGHT_QUOTES = 'K:\Projects\TradeForge\storage\midnight-fvg-quotes-v1'
# Only needed to acquire missing raw history on a new machine
python -m scripts.midnight_archive $env:TRADEFORGE_MIDNIGHT_QUOTES
python -m scripts.midnight_backtest --data $env:TRADEFORGE_MIDNIGHT_QUOTES --manifest docs/midnight-fvg/manifest.json --out .\fresh-midnight-run
python -m scripts.midnight_case 4f242f7001569256d0fa --data $env:TRADEFORGE_MIDNIGHT_QUOTES --output .\case-4f242f.json
```

Run the existing API and frontend startup scripts to browse the locators at the default port 4180. The case extraction includes source partition hash, complete predecision candles, the decision quote window and the rows adjacent to each execution quote. Each row's event history identifies the NY-session date, pair, workflow and UTC cutoff. Separate test databases isolate operator verification.

| Verification | Command or artifact |
|---|---|
| Python · 56 passed | `python -m pytest -q research_backend/tests/test_midnight_fvg.py research_backend/tests/test_fvg.py research_backend/tests/test_fvg_identity.py` |
| Frontend · 50 unit tests passed, typecheck and build passed | In `frontend`, `npm test` and `npm run build` |
| Operator browser · 6 passed with zero retries | Set `TRADEFORGE_MIDNIGHT_QUOTES` and `TRADEFORGE_E2E_PYTHON` to absolute paths; run `npm run e2e -- --config playwright.midnight.config.ts --retries=0` in `frontend` |
| Screenshots | With the PR's API on the configured preview port, set `TRADEFORGE_MIDNIGHT_URL` to its frontend origin; run `node midnight-evidence/capture.mjs` in `frontend`, then `python -m scripts.midnight_index` at repository root |
| Independent blind audit | [Original discrepancies](review/initial-findings.md) · [case comparisons, separate clean rerun and corrected verdict](review/verdict.md) |
