# Adaptive Midnight · research and paper replay

Open Forex → Market Terminal → Midnight FVG playbook. With the verified archives installed, Adaptive Midnight opens by default. Historical comparisons preserve existing replay links. Choose **Learning database** to inspect final outcomes, filter by broker, pair and outcome, and reopen a decision at its original New York cutoff.

For the learned filter, additional pivot setups and backtest results, see [phases 3 and 4](learning.md).

## One engine

A decision can come from a simultaneous sweep and reaction (V1), a sweep followed by a full M15 reaction (V2), prior M15 context followed by a sweep (V4), or an M15 retest or range reversal (V6). All use completed M3 confirmation. The shared policy uses external D1/H4 liquidity (V3), verified same-broker M1 reconstruction and broker-relative tick volume (V5), and the V6 target cap. A pattern establishes eligibility for risk checks only.

One M3 decision per pair and broker enters the simulator. If several paths coincide, any rejection vetoes the trade. Otherwise direction, entry, stop and target must agree. All paths remain in the decision evidence. One simulator manages occupancy, bid/ask execution, expiration, cancellations and exits. The adaptive paper action accepts only the frozen plan with up to 0.5% risk.

The safeguards include a 5-point stop buffer, maximum 200-point stop distance, 1.5R minimum reward and 2R cap, maximum 15-point spread and 25% spread-to-risk ratio, 5-second quote freshness, calendar coverage and a 30-minute news exclusion. Quote freshness and connection health remain separate. Historical heartbeats are unknown. No learning data, current heartbeat, manual annotation or future result can authorize an order.

## Learning database

The local research SQLite database contains three append-only relations.

- `midnight_learning_runs` stores broker, policy, input pins, receipts and ledger checksums.
- `midnight_observations` stores the decision-time feature allowlist, source partition and event key. Use this relation for features.
- `midnight_outcomes` stores terminal states, blockers, original evidence and replay links. Only closed trades have a realized return. Use this relation for labels.

The same market event can occur across feeds. The event key groups identical pair, cutoff and direction. For later evaluation, split chronologically and keep matching events together. The original and adaptive studies overlap. Never count the two studies as independent samples. June 12, 2026 supplied design examples and should stay out of an independent holdout.

Adaptive replay displays only earlier, resolved sessions with the same run, instrument, pattern and direction. These counts are descriptive. Phases 1 and 2 do not train a model, change risk limits or submit live orders. Adding a new study requires a new verified input pin and an explicit import. The read-only endpoint is `GET /api/midnight/learning` on the research service.

## Local validation on December 16, 2026

The original 7,697 observations represent 3,618 distinct event keys. There were 7,520 rejections, 126 unfilled orders and 51 closes. Adaptive replay kept every original key on its respective broker and added 109 broker observations. Of those additions, 101 were rejected, six were unfilled and two closed. The engine merged 35 overlaps, vetoing three earlier orders for excessive stop distance and one earlier trade for conflicting plans.

| Broker | Seed | Adaptive | Rejected | Unfilled | Closed | AUDUSD net R | GBPUSD net R |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MetaQuotes Demo | 2,881 | 2,921 | 2,811 | 72 | 38 | −0.357 | +5.890 |
| Exness Standard | 2,391 | 2,422 | 2,381 | 31 | 10 | −1.559 | −1.849 |
| Dukascopy | 2,425 | 2,463 | 2,433 | 26 | 4 | −2.080 | +2.000 |

All archives start January 1, 2021. Dukascopy ends August 31, 2026. The other two end December 16, 2026. Coverage differs by feed. Adaptive replay produced 3,688 distinct event keys, 181 admissions and 52 closes across feeds. Of 129 unfilled orders, 117 expired for stale quotes. The results are sensitive to broker and pair. This replay does not establish profitability or reduced live risk.

## Reproduce locally

Run in PowerShell at the project root using the existing broker archives and the frozen input studies. Choose a new output directory for each rerun.

```powershell
$python = '.\.venv\Scripts\python.exe'
$baseline = 'storage/runtime/midnight-v6-heartbeat-20261216'
$prior = 'storage/runtime/midnight-v6-fill-audit-20261216'
$output = 'storage/runtime/midnight-adaptive-recheck'
& $python -m scripts.midnight_learning $baseline --workflow reference
foreach ($broker in 'brokers-mt5','exness','dukascopy') {
    & $python -m scripts.midnight_v6_rerun $broker $prior $output --adaptive
    if ($LASTEXITCODE) { throw "Replay failed for $broker" }
}
& $python -m scripts.midnight_learning $output --workflow adaptive
& $python -m scripts.midnight_verify_cutoffs
```

The importer checks the frozen seed against [learning-seed.json](learning-seed.json). Both imports validate broker pins, session windows, partition hashes, row counts, decision times and admitted plans before one database transaction. Repeating an identical import inserts zero rows. A conflicting study under an existing pin fails.

The cutoff audit compares stored features and admission with a fresh replay through the exact decision second for all admitted cases, named patterns, overlaps and June 12 examples. This sample covers 324 decisions across both pairs and all three brokers.
