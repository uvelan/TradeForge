# Revision 5 verification boundaries

## API evidence

Run `python -B -m scripts.legacy_fixtures` from a clean environment. The command never enters either FastAPI lifespan. It creates an isolated legacy archive fixture, uses in-process ASGI requests and discards the fixture on exit. The existing desktop, database profile and terminals are unnecessary.

The reviewed control commit in [legacy-fixtures.json](legacy-fixtures.json) is the source of the response fingerprints. To reproduce, export the control revision's Python packages, add this command, the reference verifier and the frozen documentation to that export, then run the identical command in each tree with the same locked dependencies. Changes to these receipts require review. There is no automatic baseline update.

* The denial sweep sends an untrusted origin for all 524 registered methods and paths. A separate trusted control proves the dispatch detector works. Any dispatch during the sweep fails the check. This checks the outer origin boundary alone.
* The allowed set contains exactly the operations listed in the manifest. The checks compare status, media type, attachment disposition, cache policy, byte count and response SHA-256. Fixtures include a fixed-time indicator calculation, demo candles, missing and damaged archives, an empty legacy desk, and successful ZIP and Markdown downloads. Root catalog, report and broker dependencies are synthetic. The root fixtures verify expected dependency calls without a broker or service.
* Linux backend shards also observe completed responses from existing public tests. The observer records registered handler, status, direct or mounted context, media category, response digest and count. It never records parameters, payloads, tokens or host paths. The printed indices use the sorted operation register, starting at zero. Assess these only alongside the corresponding passing job, collection and outcome receipts. They guide missing fixture work. They confer no role, mount, side-effect or golden parity approval.
* The v2 evidence factory remains unmounted. There is no production reader, cursor issuer, authorization service or trading capability. The injected reader must independently validate the authenticated principal, entitled scope, cursor and current heads.

## Storage evidence

The existing Linux backend job supplies two disposable PostgreSQL 16 instances. During the migration check each receives synthetic evidence in a dedicated schema. The test binds system identifiers and canonical data paths, refuses a stale writer, tests a rolled-back receipt, checks a restricted reader, restores into a separate clean database in that profile and verifies that the restore stays quarantined. The first instance receives another fixture after the second fixture has shut down.

The fixtures explicitly control synthetic owner rows as the CI administrator. The module has no startup or activation path. A checkpoint comparison may return only quarantined or review required. No comparison can enable a writer. The CI fixture does not establish production grants, physical recovery onto a replacement cluster, an independent rights and stop witness, bidirectional outage isolation, or a live handoff.

## Release decision

The contract and storage gate remains open until all registered operations have reviewed successful and denied cases, actual profile authorization is demonstrated, and recovery, retention and exclusive ownership checks are complete. Keep downstream rollout, risk allocation, schedules, collectors, broker connections and model calls disabled.

## Supplemental private history

With the three approved read-only source variables set, `python -B -m scripts.research_offline_history` runs in the foreground. The command checks the exact chart prefixes, paired archive prices and four saved historical workflows inside isolated scratch storage. It emits aggregate counts and digests only. It requires normal Python assertions and rejects source changes. No service starts. Browser restart and relocation checks remain separate.

The saved Midnight verifier binds the original version 2 input receipt even when the current template has moved on. A different pending-order expiry reason still counts as a mismatch. The diagnostic identifies that difference only when all other reference fields agree. An incomplete comparison or any discrepancy returns a failing exit code. Neither the original reference nor the simulator is changed.

## Windows public fixtures

Run 53088268437 failed parity because the providers returned 97 sessions to one runner and 95 to the other. The two optional Dukascopy hours were unavailable on the second runner. Retain that failure in the trial history.

For each new paired trial, both the control and smoke runners must first complete the full public import, data and browser assertions, and restart check. The full receipt must account for both optional hours on 13 November 2025, either with verified source identity and tick counts or with explicit unavailability. Both full receipts are retained. A difference in optional availability is reported. Different contents for an hour observed by both runners, or different full digests with identical availability, fail comparison.

Both runners additionally build an independent preview using the 95 required public sessions and the complete catalog from their own full preview. Each repeats the browser and restart checks. The fixed preview must reproduce the same required sessions and all catalog assets as its own full import. The cross-runner comparison checks the entire fixed preview digest, including all catalog coverage. No unavailable hour is filled with synthetic data. The two previews use separate directories and run sequentially. Only evidence is shared between runners.
