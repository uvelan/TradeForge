# Continuous paper qualification

These commands run synthetic workloads from the repository root with the project Python environment, locked frontend packages, Node and Playwright Chromium installed. Use a clean checkout. Keep each report in a new private directory outside the checkout. No user profile, provider login, scheduled task or real message transport is needed.

```powershell
python -B -m scripts.qualification_sessions
python -B -m scripts.qualification_faults
python -B -m scripts.qualification_run --seconds 300 --evidence "$env:TEMP/tf-pilot-01"
python -B -m scripts.qualification_run --soak --evidence "$env:TEMP/tf-endurance-01"
```

The last command runs in the foreground for at least 72 real hours. It cannot splice short runs together. A stopped controller leaves an incomplete run. Start a new directory for a new attempt. Records are atomically replaced in `latest.json`, approximately once a minute. A clean build, unchanged engine and script hashes, at least 140 child recoveries and chart reconnects, full duration, successful checks, passing p95 targets and `continuous_72h=true` are required. The duration is a test parameter only. It does not limit the service.

## What each check exercises

* Sessions replays three weeks of calendar boundaries with targeted paper ticks, FX rollover and stream rotation. Inspect the expected gap, closure, missing calendar, special opening, overlap and daily lock checks. This is accelerated fixture time.
* Faults exercises simulated expiry, peer freshness, transport loss with open exposure, an invalid model manifest and failed strategy evaluation. Compare the input and timeline digests on repeat runs. No real token or model is needed.
* The controller runs two FX slots and two cash venues sharing a synthetic issuer. The issuer lock admits one of the cash listings. It drives the paper runtime from committed observations, simulates loss of ownership, forces a worker exit and reloads SQLite. Duplicate ownership, backwards time and a database page limit must leave both account projections unchanged. A lost acknowledgement must be retried against the same event and the old token rejected.
* The independent verifier replays native single fills and checks executable bid or ask, slippage, fees, quantities, cash, positions, pending risk, episode totals and the hash chain. The known three closed episodes leave 890 USD cents and 377 INR paise of synthetic gains, with no remaining holds. These are fixture assertions without predictive value. Other settlement and partial-fill conventions need separate checks.
* The board uses Chromium with intercepted read-only requests against the real paper chart components. It checks four rendered prices and states, decision history and execution markers. The first cycle covers reserve, open, unpriced and close. Thereafter ten seconds of host time advances a half second of feed time. Four slots remain monitored with normal protection and daily locks. Separate observation batches run strategy evaluation without opening more trades. A documented overlap wait is counted separately. The workload includes research advances, a simulated notification every other steady tick and a fresh client after each half-hour restart.

## Interpreting evidence

A short `PASS` records functional integrity only. Report p50, p95, p99 and sample counts separately for each stage. Use a strict p95 under 2 seconds for the initial reserve decision and subsequent observation batches from commit, and under 3 seconds for visible state changes and quotes from the runtime response. The first decision and four state transitions are sparse samples. The quote and shadow timings are separate series. Receipt timestamps equal source timestamps by construction. Network latency, broker throughput, intrabar eligibility and real notifications remain unmeasured.

For an optional concurrent model comparison run the same short pilot with `--model-digest <approved-digest> --port <dedicated-local-port>` on a pre-provisioned loopback Ollama instance. The benchmark checks synthetic explanations in a separate process. It cannot change policy. Record grounding and latency separately. RAM and GPU use are sampled host totals when available.

The controller samples at startup, approximately once a minute and at completion. It records the maximum observed profile size and queued tasks. The queue has 16 slots. Compare the first and last worker resident set readings within each restart interval after observation begins. Repeated growth warrants investigation. These are process readings, not Python heap allocations. Only a bounded run summary, latency samples for the fixed test window and one memory summary per generation are retained during the test. Each update replaces the same private report. The controller reports `LOW_DISK` and stops if the evidence or temporary volume has less than 1 GiB free at a sample. It never deletes existing recordings or user evidence.

Preserve the build SHA, exact command, evidence and failure logs privately. A failed gate or missing evidence prevents qualification. Report per market, horizon, strategy revision and operating mode. This suite covers the controlled desktop intraday workload only. It cannot certify a live provider, private history, PostgreSQL recovery, investment or swing behavior. Real-feed observation requires independent authorization and a separate record of sessions, gaps, fills, decisions and alerts. No release or broker mode is enabled by these scripts.

To roll back, stop the foreground controller and revert the qualification changes. Fixture data is temporary. There is no application schema change.
