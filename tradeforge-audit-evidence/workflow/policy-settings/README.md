# Strategy Builder policy settings

All 49 coordinator inventory IDs passed at the draft authoring layer. In Chromium at 1440×900, the normal Strategy Builder controls edited the strategy, sent a definition to the mounted API, saved an immutable first version, and reopened the version through the library after a page reload. The reconciliation compares the request, validated definition, saved definition, reopened definition and control value for each exact ID. It uses isolated loopback FastAPI/Vite services and a temporary store. [Per-ID results](policy-settings.csv) · [Full HTTP and control receipts](receipt.json) · [Browser log](browser.log)

| Check | Result |
|---|---|
| Evidence scope | The GBPUSD/EURUSD role switch, MT5 saved sources and 2/15-second modeled delays persisted in one BID draft. ASK persisted on both Dukascopy lanes in a separate draft. Simultaneous MT5 and ASK produced UNSUPPORTED_BASIS. |
| Frames and time bounds | Context M1 and trigger M1 each persisted with the other frame still declaring M5 for the existing producers. Setting both to M1 left the M5 producers unbound. M1 order expiry and time exit were rejected when both declared strategy frames were M5, then validated and persisted with M1 added to scope. |
| Forex calendar | Europe/London, Sunday 22:15 and Friday 21:45 persisted on the weekly draft. A separate continuous draft reopened with the calendar switched and the conditional weekly inputs hidden. |
| Purpose | Changing the template to strict recorded with Dukascopy produced RECORDED_SCOPE. A draft with both instruments on MT5 saved, BID and zero modeled latency persisted STRICT_RECORDED. This case did not include recorded arrivals. |
| Attempt, entry, costs and management | Continuous activation, setup-origin expiry, CRT alias, candidate limit 11 and a comparison LONG limit order at 1.29851 BID persisted with risk caps, transaction costs, stop, target, break-even, trailing, partial and time exit values. Earliest execution and the CRT alias were explicitly cleared and restored before validation. |
| Dependent validation | A 0.25% traded-instrument cap against 0.5% proposed risk produced RISK_CAP_BELOW_INTENT. Break-even at the target produced MANAGEMENT_AFTER_TARGET. The 35% exit at 1.2R with final target 2.5R yielded 2.045R gross and failed a 2.45R configured minimum. The server rejected the invalid Save request with 422. Zero target and candidate limit 129 returned schema errors. |
| Incomplete draft | LIMIT with no fixed price saved as a draft, and readiness identified the missing price. The valid management draft also lacked trigger, invalidation and top-level strategy expiry, so it remained a draft. |

## Evaluator coverage

Draft acceptance and persistence do not establish that an evaluator used the changed values. The 49 exact rows track field-level evaluator consumption separately. The earlier genuine evaluator sweep exercised paired historical timing and reconstructed matched decision IDs, with zero entry intents. That supports those specific recipes and offers no position outcome against which to compare altered risk, fees or management. A strict recorded run needs matching recorded arrival evidence. The engine source shows where attempt limits, activation and expiry origin influence evaluation, and where risk and management policies are fingerprinted on an intent. This browser check did not independently validate those effects or each management policy on a filled position. [Earlier evaluator study](../evaluator-study.log) · [Attempt evaluator source](../../../research_backend/app/strategy_evaluator.py) · [Historical admission](../../../research_backend/app/historical_strategy_inputs.py)

## Reproduction

~~~powershell
.\.venv\Scripts\python.exe tradeforge-audit-evidence/workflow/policy-settings/run.py
.\.venv\Scripts\python.exe tradeforge-audit-evidence/workflow/policy-settings/reconcile.py
~~~

The first probe used exact accessible-label matching that did not find a nested select. The runner now locates those controls by their label text. The dependency-first pass established which proposed combinations the validator rejects, and the final run retains those cases alongside the compatible variants. [First probe](runner-first.log) · [Dependency-first probe](dependency-first.log) · [Browser script](settings.mjs)
