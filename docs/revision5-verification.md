# Revision 5 verification boundaries

## API evidence

Run `python -B -m scripts.legacy_fixtures` from a clean environment. The command never enters either FastAPI lifespan. It creates an isolated legacy archive fixture, uses in-process ASGI requests and discards the fixture on exit. The existing desktop, database profile and terminals are unnecessary.

The reviewed control commit in [legacy-fixtures.json](legacy-fixtures.json) is the source of the response fingerprints. To reproduce, export the control revision's Python packages, add this command, the reference verifier and the frozen documentation to that export, then run the identical command in each tree with the same locked dependencies. Changes to these receipts require review. There is no automatic baseline update.

* The denial sweep sends an untrusted origin for all 524 registered methods and paths. A separate trusted control proves the dispatch detector works. Any dispatch during the sweep fails the check. This checks the outer origin boundary alone.
* A separate sweep exercises the actual middleware stacks in local and managed modes, using an inert terminal router. All 524 operations should reach the local router. Only six read operations may reach it under supervision. The 517 research routes also pass through the standalone research middleware checks. A policy probe never counts as a successful business response.
* The allowed set contains exactly the operations listed in the manifest. The checks compare status, media type, attachment disposition, cache policy, byte count and response SHA-256. Fixtures include a fixed-time indicator calculation, demo candles, missing and damaged archives, an empty legacy desk, and successful ZIP and Markdown downloads. The 146 positive operations include journal creation, synthetic plan changes, strategy history, India desk and FX lab reads. The test blocks network access and subprocess creation. Clock, disk capacity, generated identifiers, root catalog, report and broker dependencies are synthetic. The root fixtures verify expected dependency calls without a broker or service.
* Linux backend shards also observe completed responses from existing public tests. The observer records registered handler, status, direct or mounted context, media category, response digest and count. It never records parameters, payloads, tokens or host paths. The printed indices use the sorted operation register, starting at zero. Assess these only alongside the corresponding passing job, collection and outcome receipts. They guide missing fixture work. They confer no role, mount, side-effect or golden parity approval.
* The v2 evidence factory remains unmounted. LocalReader consumes complete immutable cuts from one profile. It rechecks the principal, operation, snapshot and time-scoped rights, binds cursors to each snapshot and page size, and rejects stale decisions. Authority and publication inputs are injected. Connecting a production identity source and proving transactional publication are still required.

## Storage evidence

The Linux backend job exercises dedicated PostgreSQL 16 fixtures. The intake role can execute only the checked append function in the evidence schema. Test session ownership, stale writers, rollback, restricted reader grants and independent writes after stopping either market fixture. Recover into separate databases and then into fresh clusters after removing the original disposable clusters. Reconstruct an older image with a separately checked tail, tombstone a revoked payload before insertion and verify that a changed retention revision aborts the transaction.

The CI administrator manages synthetic owner rows. The comparison can only require quarantine or review. No comparison can enable a writer. These are logical evidence restores with simulated independent authority. They cannot establish production grants, durable off-host authority, physical backup recovery, purge of derived artifacts or a live handoff.

## Release decision

The contract and storage gate remains open until all registered operations have reviewed successful and denied cases, actual profile authorization is demonstrated, and recovery, retention and exclusive ownership checks are complete. Keep downstream rollout, risk allocation, schedules, collectors, broker connections and model calls disabled.

## Supplemental private history

With the three approved read-only source variables set, `python -B -m scripts.research_offline_history` runs in the foreground. The command checks the exact chart prefixes, paired archive prices and four saved historical workflows inside isolated scratch storage. It emits aggregate counts and digests only. It requires normal Python assertions and rejects source changes. No service starts. Browser restart and relocation checks remain separate.

The saved Midnight verifier binds the original version 2 input receipt even when the current template has moved on. A different pending-order expiry reason still counts as a mismatch. The diagnostic identifies that difference only when all other reference fields agree. An incomplete comparison or any discrepancy returns a failing exit code. Neither the original reference nor the simulator is changed.

For historical attribution only, add `--archive-engine` in a full local checkout. Both receipts must name the same commit. Git lazy fetching is disabled, and the original simulator blob must match its reviewed digest before use. This runs the historical simulator with the current application, calendar dependency and verifier. It is a separate result from the mandatory current-engine comparison. No success here overrides a current discrepancy.

## Windows public fixtures

Run 53088268437 failed parity because the providers returned 97 sessions to one runner and 95 to the other. The two optional Dukascopy hours were unavailable on the second runner. Retain that failure in the trial history.

For each new paired trial, both the control and smoke runners must first complete the full public import, data and browser assertions, and restart check. The full receipt must account for both optional hours on 13 November 2025, either with verified source identity and tick counts or with explicit unavailability. Both full receipts are retained. A difference in optional availability is reported. Different contents for an hour observed by both runners, or different full digests with identical availability, fail comparison.

Both runners additionally build an independent preview using the 95 required public sessions and the complete catalog from their own full preview. Each repeats the browser and restart checks. The fixed preview must reproduce the same required sessions and all catalog assets as its own full import. The cross-runner comparison checks the entire fixed preview digest, including all catalog coverage. No unavailable hour is filled with synthetic data. The two previews use separate directories and run sequentially. Only evidence is shared between runners.
