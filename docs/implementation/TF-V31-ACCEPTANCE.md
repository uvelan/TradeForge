# V3.1 paper evaluation

## Scope and rollback

This candidate adds offline comparison tools, optional writer checks and a read-only evaluation view. It does not start a trading session, enable order routing, authorize research calls, modify risk limits or retire an existing comparison book. Session activation and live observation require separate decisions. Neither reviewer agreement nor a profitable synthetic fixture grants trading authority.

To withdraw the report, unset the three snapshot settings below for the next isolated launch. Discard derived trials and return to the prior approved build for future work. Preserve the native ledgers, publication cursors and prior policy for any open obligations. Before any operational rollback, freeze increases and reconcile open positions, reservations and settlement. Never restore an old active snapshot on top of a current ledger.

## Reading an evaluation

Use a flat, detached directory containing the complete inventory in `research_backend/app/replay/contracts.py`. The protection export uses an underscore in place of the directory separator. Obtain independent SHA-256 pins for the source manifest and strategic naming registry before reading. Never point the reader at a running profile. Verify offline with the command below, replacing placeholders locally.

```text
python -m scripts.v31_receipts SNAPSHOT --manifest-digest MANIFEST_SHA256 --names-digest NAMES_SHA256
```

The CLI emits private evidence to standard output or a sanitized rejection on failure. Keep all evidence, paths and pins outside Git. Set `TRADEFORGE_V31_SNAPSHOT` to the absolute directory, `TRADEFORGE_V31_MANIFEST_SHA256` to the verified manifest pin and `TRADEFORGE_V31_NAMES_SHA256` to the registry pin only for an isolated local API process. Open `/?v31` in its local frontend. The view reads `GET /api/v31/report`. No query parameter selects files. An absent or unverifiable report returns HTTP 503. The existing restricted supervisor allowlist remains unchanged.

- Start with open, pending, unpriced and unsettled obligations. Check reduction permission and quote timing separately from process health. A missing field conveys no permission or balance.
- Compare Gap Retest, Trend Alignment, Setup Quality and Exposure Guard by source family and parent. Completion never establishes when a decision was visible. A known refusal and an unknown result have different meanings.
- Retain the original window and subsequent settlement as separate observations. A protective exit can occur inside the window. Never sum cash across alternative books.

## Offline interfaces

| Question | Entry point | Evidence and limits |
|---|---|---|
| Do the histories survive a reader change? | `legacy.rehearse` | Authenticated native bytes, independent inventory and cash reconciliation, disposable backup, export, restore and rollback. Actual drain transitions require both checkpoints. |
| Did review improve selection? | `opportunities.detect`, `attribution.compare` | Supply a frozen calendar, complete ordered single-session FX tape and per-consumer deliveries. Compare immediate, wait-only, matched and reviewed paths. Missing material timing excludes dependent comparisons. |
| Did the exposure filter help? | `compare` with `gap`, `hold_only` and `full` | Each branch has its own slots and balances. The synthetic grid uses 1,000-unit fills. A partial fill prevents further increases. A gap can exceed modeled loss. |
| Can a paper obligation be reduced? | `paper_authority.Guard`, `paper_runtime.tick` with explicit fences, `paper_recovery.Store` | Inject authenticated scope, clock and pinned opening inventory under the writer lock. Recovery stores are disposable full-reduction simulations. They do not replace production ledgers or establish power-loss resilience. |
| Are India settlements comparable? | `venues.diagnostic` and `venues.post_window` | Keep exchange fees, currency, issuer and settlement identity. A diagnostic PASS has no entry intent. No cash pooling with FX or between independent diagnostics. |
| Does a trial justify release review? | `qualification.Registry` | Register controls, holdout, limits and objective before scoring. Use a trusted registrar with one shared lineage per study. The in-memory registry is a rehearsal and cannot enforce cross-process isolation. There is no automatic promotion. |
| Can research spend money? | `meter.Gateway` | Synthetic dispatches only. Work limit USD 90, including USD 81 planned and USD 9 flexibility, plus USD 10 outside that limit. Unacknowledged reservations persist. External billing and routing remain unverified. |

## Verification

Run `python -m pytest -q tests/v31` in a disposable Python 3.13 environment with the repository dependencies. Run `npm --prefix frontend run build`, `npm --prefix frontend test` and `npm --prefix frontend run e2e -- e2e/v31 --workers=1 --retries=0` with isolated loopback ports and `TRADEFORGE_E2E_PYTHON` pointing to that interpreter. Only the browser fixture server supplies synthetic data by default.

The tests cover identity and timing, both native history families, stale observation, distinct action grants, crash points and duplicate delivery, contribution and holdout integrity, budget concurrency and venue settlement. These are engineering checks. A prospective candidate still needs a registered, untouched evaluation with qualifying paired sessions, sufficient distinct settled opportunities, strict positive return bounds against all controls, risk checks and independent approval.
