# Adaptive Midnight · Confirmation, monitoring and paper validation

Open **Forex → Midnight FVG → Paper validation**. Select a broker, pair and either the historical rehearsal or independent forward sample. The USD book combines both pairs within the selected broker. The comparison and order history below it show the selected pair before portfolio limits. The portfolio column explains which proposed orders the book blocked. The time link opens the original historical decision.

The dashboard refreshes the forward sample every minute. It has read access only. The studies do not authorize live trading, submit account orders, change the default strategy or update the operator journal.

## Cross-broker confirmation

This completes the cross-broker part of [Phase 8](market-regimes.md). The gate only removes orders. Both sides must have submitted the original control order, retained it through the regime filter and matched on pair, exact M3 decision timestamp, direction and setup family. A peer's fill, subsequent price and profit have no vote. The local simulation keeps its own entry, stop, target, units, quote sequence and cancellations. Skipping an order never reopens a previously occupied slot.

MetaQuotes Demo and Exness Standard confirm each other. Dukascopy accepts either of those feeds. Its shorter publication history cannot retroactively change the other two results. A missing required session stays pending until both pairs and all designated peer receipts are available. These are post-close comparisons of decision-time signals. They do not measure whether another broker's signal could arrive in time for execution.

## Phase 9 · Monitoring and risk

The monitor compares Phases 6–8 and the new confirmation rule with the same frozen Phase 5 control. Each broker, pair and sample has its own history. It checks source identities, training pins, ledger receipts, session order, order geometry and controls. Daily files include both pairs, previous receipt and source hashes. Before publishing a new day, the monitor rechecks each pair’s actual tick file against the captured digest. It verifies prior receipt chains once per read and checks for new evidence on the next poll. Changed results block publication. The local hashes detect drift and assume a trusted machine.

The paper route starts with cross-broker confirmation. At each session close, it switches permanently to the control for subsequent sessions if any of these conditions holds.

- The challenger or control has an unresolved execution.
- The challenger reaches a 3R drawdown from its peak.
- It trails the control by at least 2R after at least five distinct days with closes on either side.

The raw comparisons continue after rollback. No historical outcome can trigger a forward rollback. A manual review flag requires 30 distinct forward days with closes for **each** policy, higher positive net R than the control, no deeper drawdown and no lower win rate. This flag has no execution authority.

### Shared USD risk limits

These initial research limits use a separate simulated $10,000 book for each broker. The first accepted proposal reserves the entire New York day across AUDUSD and GBPUSD, even if unfilled. Ties sort by pair, then case. This conservative daily cap prevents overlapping USD exposure without using future exit information.

- Reject fixed orders above 0.5% of current equity or $50. Never resize or increase exposure.
- Reserve planned risk against a $100 gross weekly loss budget, reset on the next ISO week, and a $200 peak-to-equity drawdown budget. Wins cannot replenish the weekly budget.
- Halt on unresolved exposure or a realized drawdown of $200. A simulated stop can lose more than the planned amount. The book records the full loss.
- The emergency stop below blocks further paper publication until a fresh registration. A publication already holding the file lock may finish before the stop returns. No later publication can pass the stop. It leaves previous decisions, comparisons and the broker account untouched.

## Phase 10 · Rehearsal results

The comparison used 9,170 scheduled pair sessions. Both MetaQuotes and Exness cover January 2021 through December 16, 2026. Dukascopy ends August 31, 2026. Research reuses the original zero additional fee and slippage assumptions.

| Pair-level policy across feeds | Orders | Stale | Closed | Wins | Win rate | Net R |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen control | 177 | 113 | 51 | 16 | 31.37% | +3.045 |
| Cross-broker confirmation | 59 | 35 | 19 | 5 | 26.32% | −2.164 |
| Confirmation with rollback | 127 | 83 | 35 | 11 | 31.43% | +0.940 |

The 19 confirmed closes represent 11 distinct combinations of pair, side and timestamp. Broker observations overlap. The control performed better in aggregate. Both MetaQuotes pairs rolled back due to a deficit, GBPUSD after February 7, 2022 and AUDUSD after November 25, 2022.

| Separate simulated USD books | Accepted | Blocked | Closed | Wins | Ending equity | Max drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MetaQuotes Demo | 82 | 6 | 24 | 8 | $10,086.61 | $115.75 |
| Exness Standard | 16 | 4 | 6 | 2 | $9,975.33 | $100.71 |
| Dukascopy | 8 | 11 | 2 | 0 | $9,919.80 | $80.20 |

Eighteen orders exceeded the equity-based risk limit and three hit the shared slot limit. The books are alternatives. No challenger was promoted.

## Running the studies

Run from the repository root. First reproduce [forward validation](forward-validation.md), [continuation](continuation.md) and [market regimes](market-regimes.md) in the same checkout. The source registrations pin file bytes, including line endings. Preserve their original code and training inputs. For new studies set `TRADEFORGE_FORWARD_STUDY`, `TRADEFORGE_CONTINUATION_STUDY`, `TRADEFORGE_REGIME_STUDY` and `TRADEFORGE_MONITOR_STUDY` to the corresponding directories. The source directories use the December 17, 2026 registrations under `storage/runtime`. The reviewed monitor defaults to `storage/runtime/midnight-monitor-reviewed-20261217`. Preserve earlier registrations for audit. Use a fresh monitor directory after a code change and register before the next eligible session.

Register once before the first eligible New York midnight in a new monitor directory. Registration rehearses the historical ledgers. The paper registration pins the risk policy and monitor separately.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m scripts.midnight_monitor register
if ($LASTEXITCODE) { throw 'Monitor registration failed' }
& $py -m scripts.midnight_paper register
```

For an existing registration, run one local catch-up or poll every five minutes. The second command keeps running. Use only one writer. The local study started with `--watch --follow-existing` to defer to the existing first-session capture and continuation workers. It consumes verified files while the process is running. No service is installed.

```powershell
& $py -m scripts.midnight_monitor_worker
& $py -m scripts.midnight_monitor_worker --watch --follow-existing
```

Use `--capture` only when this worker owns data collection. It requests the next due weekday per broker from 05:05 New York, including the historical warmup. With `--watch --capture` it retries hourly and can download large archives. Calendar coverage and broker publication delays still apply. Missing receipts cannot be skipped. Without `--capture`, subsequent input days require a separate collector. The December 17 one-shot capture does not repeat.

To issue the one-way emergency stop, run the following command in the same study environment.

```powershell
& $py -m scripts.midnight_paper stop
```

The registered paper simulation is a prospective, post-close replay of verified quotes. It cannot establish live fill quality or future profitability. Forward validation was pending at registration.
