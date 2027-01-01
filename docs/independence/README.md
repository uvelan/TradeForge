# Independent market services · P01 control

The source of truth for this freeze is the reviewed tree in baseline.json. The campaign revision identifies a separate stopped historical control. Leave its storage, configuration, consent, account state, startup and risk limits alone. This change introduces no application entry point, collector, schedule, model request, allocation or broker permission. The release candidate remains unqualified.

## Reproduce without starting a service

Run these commands in a clean pinned Python 3.13 environment from the repository root. The original diagnostic requires the three control blobs. Use this commit for the diagnostic after later work changes the reader.

```sh
python -B -m scripts.research_control
python -B -m scripts.verify_independence
python -B -m pytest -q tests/test_independence.py research_backend/tests/test_research_discovery.py
```

The diagnostic preserves the observed empty ticker, the separate wildcard substitution, and the **resolved** issuer displaced by 513 newer unrelated facts. It stubs the fact window and uses the original desk and RSS functions. The research_facts specialist is a separate scoped reader. It already passes its own crowding test. Treat the historical result as a reproduction, never a required defect in the corrected reader.

The API test generates declarations for the two mounted FastAPI objects without entering either lifespan. It covers request bodies, components, paths and operation IDs independent of ordering. It checks the observation middleware against a stub downstream for every inventoried operation. The six allowed GETs do not grant agents any permission. All 524 legacy success schemas are empty. Before redirecting a client, prove the actual returned fields, files, failures, scope and effects with the real allowed and denied fixtures. Keep new routes separately identifiable. Never replace the golden files to make a drift check pass.

## Control population and measurement

- Keep the dated Indian ten-issuer control separate by exchange. Freeze I1, S1 and L1/L2 parameters in strategies.csv. Preserve the other twelve definitions for their original phases. Use only fully available, authorised evidence at the venue clock. A listing on another exchange cannot complete a missing session.
- Keep the FX control in native pair, broker, account and session units. Freeze source timestamps and ordered local receipts. A calendar does not supply an actual or an expectation. No model can clear an existing restriction.
- Generate each market's universe and decision clocks before running any arm. Freeze the independently adjudicated ledger separately. The discovery fixture uses a recovered India filing and a separately recovered FX leg, plus a missed-by-all event per market. Truth joins only after discovery. A missing output is an error. Never backdate a receipt. These synthetic probes only test the denominator and eligibility contract.
- Compare A incumbent, B repaired collection, C structured ML, D fixed-context review and E bounded adaptive review. Register all attempted variants before selection. Split chronologically by original event, purge overlapping observation and label windows and embargo the maximum relevant dependency horizon. Keep an untouched single-use holdout. Report paired after-cost improvement, uncertainty adjusted for all trials, drawdown and tail loss by venue and horizon. Require positive net results and a positive adjusted lower improvement bound, no deterioration of approved risk, adequate power and independent verification. Retain all original study floors. Missing rights, unsealed splits, weak samples or absent controls mean HOLD.
- The original offline chart control uses the approved T10 CSV hashes and exact rational calculations. The separate India receipt covers a local historical BSE archive. Keep private manifests and raw timings local. These timings measure fixture access only. No exchange, live agent or trading latency is inferred. Record initial call and median and nearest-rank p95 of 20 subsequent calls on the same hardware. A later performance claim requires paired controlled trials.

## Evidence boundaries

The source inventory covers 4,262 tracked objects. imports.csv lists static imports across the two Python packages. journeys.csv records the UI test files and their original Git blob identities, including script tests. The 183 storage references are static candidates. Unknown mixed records and live storage ownership block transfers. The 20 startup targets and eight scheduled identities are separate lists. Disabled work remains disabled. Preserve all 17 capability groups until explicit parity, including application screens, charts, exports, notifications and the combined legacy experience.

For each input in sources.csv default new usage to disabled until its rights, cadence, approved clock, retention and model-use policies are established. No paid services or cloud fallbacks are enabled. Unknown private or model artefacts stay unavailable. Keep all original effective limits and the stricter restriction whenever evidence conflicts. No fallback to a larger preset, fresh daily allowance, replacement account or additional slot is allowed.

Review jobs.json against the workflow definitions and qualification.csv. Capture the final tested source, input and workflow digests, each job identity, attempt and artifact. Three Windows trials each require verify, 12 matrix jobs and parity. Require all Linux, research, load, packaging, storage and independent proofs. Skipped or incomplete evidence never qualifies. The 11 private tests require independent local inputs and before and after inventories. An earlier waiver does not apply.

No CI status, observed fixture or coverage index implies release permission. No background worker or temporary service is needed to run the three control commands above.

## Reference receipt

The host handover for checkpoint 3995 recorded STOPPED at 08:39:52 IST on 1 January 2027 with zero open positions or fills. This is a historical statement. No account or risk setting is inferred from it. The risk register specifies invariants for verification, not live policy authorisation.

The legacy FX historical receipt is pinned by Git object in baseline.json. The separate India reference is the announcement metadata at sanoramv/Sector-Dashboard commit b1dbc6b3a3f2fdffbcf18b988bfda93a9082df8c, public/data/announcements.json. An offline ten-symbol projection retained 72 distinct IDs from 3,475 items. Treat it as an archive only. No original receipt clock, licensed full-text use or live completeness can be inferred. Keep local reference data out of source control. population.json and adjudication.json are separate synthetic fixtures. Their exact bytes are bound to the reviewed manifest.

All private browser runs, final-candidate CI, rendered UI parity and effective host risk acceptance remain pending. No private snapshot path or content is included.
