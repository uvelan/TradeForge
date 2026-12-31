# TradeForge India v3.3 | Offline research workbench

The India module is an opt-in research package. It does not register application routes, migrate an existing database, collect quotes, start workers, connect to an account, place orders or authorize deployment. New operational funding stays at ₹0. The existing ten-company venue diagnostics, FX limits and live evaluation files are outside this package.

## Run in a disposable checkout

Use the repository's Python 3.13 environment with the locked dependencies installed. Choose a new output directory. Run the following from the isolated checkout in PowerShell 7.4 or later.

```powershell
New-Item -ItemType Directory -Path .tradeforge-local/india33-output -ErrorAction Stop
python -B -m research_backend.app.india33 > .tradeforge-local/india33-output/research.html
python -B -m research_backend.app.india33 --format json > .tradeforge-local/india33-output/report.json
python -B -m research_backend.app.india33 --format md > .tradeforge-local/india33-output/journal.md
python -B -m research_backend.app.india33 --format csv > .tradeforge-local/india33-output/screen.csv
$cases = Get-ChildItem research_backend/tests/test_india33*.py
python -B -m pytest -q -p no:cacheprovider $cases.FullName
```

Open the HTML locally. Select a horizon, filter issuers and open the evidence row. The paper comparison below uses the top eligible issuer on each horizon, independent of the selected detail row. Numbers in the supplied fixtures describe invented paths. Prices and fees in the JSON trade records are integer paise. Company valuation samples use INR per share and financial statement totals use INR millions. The ownership views are unfunded normalized weights.

The optional `--development` switch accepts the previously reviewed 30 December 2026 paired CSV via binary standard input. The importer accepts only the frozen file digest. It validates matched denominators and reports descriptive per-opportunity deltas separately. It never trains the screens, funds the cash ledger or opens a reserved study. No proprietary historical input is shipped.

## Component boundaries

- `market` supports revision cutoffs, dated listing exclusion, 20-session history, per-side freshness, independent bid reduction, issuer routing, protected request capacity and rolling limits. Provider capabilities and prices are synthetic. A current trade alone cannot refresh a bid.
- `signals_screen`, `signals` and `signals_replay` cover completed bars, opening break and pullback gates, momentum, ATR, stop ratchets, typed forecast observations and per-holding missing sessions. The daily proxy cannot certify an execution. The dashboard compares a synthetic time exit, stop and bracket under a fixed fee schedule. A separate seeded test exercises partial disposal after a split.
- `replay` links the frozen plan, quote path, simulated provider clock, calendar and single-lot ledger. `ledger` and `ledger_state` fence pending, held, uncertain, disputed and unsettled commitments. Each hypothetical alternative starts from its own snapshot of the same ₹1,000 budget. Costs, drawdown and prior losses apply. A timer can become due before an executable sale. Never pool alternatives.
- `ownership_facts`, `ownership` and `ownership_history` rank comparable businesses and banks from dated fixture statements. They retain issuer and sector limits, both turnover checks, whole-share affordability, governance exclusions, entitlement corrections, cash claims and time-weighted comparisons.
- `study_contract`, `study`, `study_replay` and `study_stats` provide an isolated rehearsal registry. Use one selected graph per temporary authority. Test identities, digests, a local rollback witness, synthetic outcomes and training attestations are for exercising failure paths only. They do not provide a production signature service or an independent trusted registry. Do not use these classes for actual holdout access.

## Decision and rollback

All three research decisions default to HOLD. An intraday opportunity must end inside its registered unit. Both comparison paths must retain positive wealth throughout and the candidate must finish above its starting wealth after compounding. A conflicting filing revision invalidates the affected evidence even if a newer revision arrived first. Before a genuine study, verify source rights, calendar and timestamp semantics, historical constituents, corporate actions, coverage, benchmark, actual fees, independent blocks, blinded feasibility and joint power. A separate reviewed data adapter, grant authority and independent approvals on the exact artifact would be required for such a study. The current minimum of 100 whole annual units keeps ordinary ownership examples descriptive. No automatic promotion exists.

Synthetic storage is in memory by default. File-based ledger tests use a new temporary path with the `.india33.sqlite` suffix. Test-only study storage uses a fresh `india33-rehearsal` directory under the temporary root. The tests exercise deterministic journal import, a separate backup and restored balances. A split that leaves only a fractional entitlement removes the obsolete share mark. The claim still blocks reuse until it is valued and settled. Unsupported namespaces and changed mandates fail closed. Do not attach existing account files or restart a consumed trial. Rollback consists of ceasing the isolated run and retaining its read-only report. Never overwrite financial history, close a live position or rewind an operational database.

## Independent review checkpoints

Use contracts and negative tests first. Integrate common quote and ledger paths and pin the complete change. Require an independent safety verdict before any approved study. Bind every participating safety review to the family manifest and allow only one coordinated consumption. Validate immutable results independently for each horizon. Missing evidence leaves that horizon disabled. No release decision or capital permission follows from a passing test suite.
